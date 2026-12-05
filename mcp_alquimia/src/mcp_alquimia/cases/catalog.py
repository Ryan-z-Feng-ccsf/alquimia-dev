"""Describe registered cases and stage one engine's input for an engine process.

Cases are defined in cases.registry. Files an input depends on (chemical
databases, ONNX models) are read from the input itself, and chemistry changes
are written into the staged copy, never into the benchmark.
"""

from collections.abc import Mapping
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any

from ..chemistry.input_document import EDITABLE_ENGINES
from ..chemistry.patch import patch_chemistry, read_chemistry
from ..chemistry.value_limits import describe_limits
from ..requests.setup import ChemistryRequest, SetupRequest
from ..utils.paths import BATCH_CHEM_DIR
from ..utils.units import CHEMISTRY_UNITS
from .registry import CASES, CaseSpec, EngineInput


# PFLOTRAN "DATABASE ./x.dat" and CrunchFlow "database x.dbs" / "kinetic_database x.dbsx".
# Requiring whitespace after the keyword excludes "database_sweep".
_DATABASE_LINE = re.compile(
    r"^\s*(?:kinetic_)?database\s+['\"]?([^\s'\"]+)", re.IGNORECASE
)


def _safe_relative(name: str) -> str | None:
    """Normalize a path from an input file; None if it could leave the input directory."""
    normalized = os.path.normpath(name)
    if os.path.isabs(normalized) or normalized == ".." or normalized.startswith(".." + os.sep):
        return None
    return normalized


def input_path(repository: str | Path, engine_input: EngineInput) -> Path:
    """Absolute path of an engine input in the repository's benchmarks."""
    return (Path(repository) / BATCH_CHEM_DIR / engine_input.input_file).resolve()


def referenced_files(input_file: Path, engine: str) -> tuple[str, ...]:
    """Read the files an input depends on, excluding the input file itself.

    ONNX configs name their model in a top-level ``model`` key. PFLOTRAN and
    CrunchFlow inputs name chemical databases on ``database`` lines.

    Args:
        input_file: Existing native input file.
        engine: Canonical engine name.

    Returns:
        Unique relative paths in the order they are referenced. A reference that
        would escape the input's directory is kept as given so that staging
        reports it instead of silently dropping it.
    """
    if engine == "ONNX":
        # ONNX
        model = json.loads(input_file.read_text()).get("model")
        names = [model] if isinstance(model, str) else []
    else:
        # Dynamically read the .dbs / .dat / .dbsx
        # Results (example): ch4-o2.dbsx
        names = [match.group(1)
                 for line in input_file.read_text(errors="replace").splitlines()
                 if (match := _DATABASE_LINE.match(line))]
    unique = []
    for name in names:
        name = _safe_relative(name) or name
        if name not in unique:
            unique.append(name)
    return tuple(unique)


def required_files(
    repository: str | Path, engine_input: EngineInput
) -> tuple[str, ...]:
    """The input's file name followed by the files it references."""
    path = input_path(repository, engine_input)
    referenced = referenced_files(path, engine_input.engine) if path.is_file() else ()
    return (path.name, *referenced)


def missing_files(repository: str | Path, engine_input: EngineInput) -> list[str]:
    """Paths, relative to the input's directory, that are required but absent."""
    directory = input_path(repository, engine_input).parent
    return [name for name in required_files(repository, engine_input)
            if not (directory / name).is_file()]


def list_cases(
    repository: str | Path, cases: Mapping[str, CaseSpec] = CASES
) -> dict[str, Any]:
    """Describe the cases compactly: shared defaults once, then each case.

    Physical defaults are not repeated here; setup's request schema shows them.

    Args:
        repository: Checkout containing benchmarks/batch_chem.
        cases: Cases to describe, keyed by name.

    Returns:
        "defaults" (dt in s, max_steps), "cases" (each case's engines and
        description, "desc"), and "missing_files" (case to engine to absent
        files) only if any is absent.
    """
    missing: dict[str, dict[str, list[str]]] = {}
    for spec in cases.values():
        for engine_input in spec.inputs:
            if files := missing_files(repository, engine_input):
                missing.setdefault(spec.name, {})[engine_input.engine] = files
    listing = {
        "defaults": {"dt": CaseSpec.dt, "max_steps": CaseSpec.max_steps},
        "cases": {
            spec.name: {
                "engines": [engine_input.engine for engine_input in spec.inputs],
                "desc": spec.description,
            }
            for spec in cases.values()
        },
    }
    if missing:
        listing["missing_files"] = missing
    return listing


def _condition(engine_input: EngineInput, request: SetupRequest | None) -> str:
    """The requested initial condition, or the input's default.

    Raises:
        ValueError: The requested condition is not defined by the input.
    """
    condition = (
        request.initial_condition if request and request.initial_condition else None
    )
    if condition is None:
        return engine_input.conditions[0]
    if condition.lower() not in (name.lower() for name in engine_input.conditions):
        raise ValueError(
            f"Unknown initial condition {condition!r} for {engine_input.engine}; "
            f"valid: {', '.join(engine_input.conditions)}"
        )
    return condition


def build_setup(
    engine_input: EngineInput, request: SetupRequest | None = None
) -> dict[str, Any]:
    """Turn a validated request into native setup arguments for one engine input.

    Args:
        engine_input: The engine and input to set up.
        request: Optional validated settings; its defaults apply when omitted.
            Physical settings are density (kg/m^3), porosity, temperature (degC),
            pressure (Pa), volume (m^3) and saturation; initial_condition names a
            condition in the input.

    Returns:
        The engine, input file name, initial condition, and the six numeric settings.

    Raises:
        ValueError: The requested initial condition is not defined by the input.
    """
    request = request or SetupRequest()
    return {
        "engine": engine_input.engine,
        "input_file": Path(engine_input.input_file).name,
        "initial_condition": _condition(engine_input, request),
        **request.physical(),
    }


def get_chemistry(repository: str | Path, spec: CaseSpec, engine: str) -> dict[str, Any]:
    """Summarize one engine input's default initial chemistry in engine-independent units.

    Raises:
        ValueError: The case has no input for the engine, or the engine cannot be edited.
        OSError: The input cannot be read.
    """
    engine_input = spec.input_for(engine)
    return {
        "case": spec.name,
        "engine": engine_input.engine,
        "units": CHEMISTRY_UNITS,
        "limits": describe_limits(),
        **read_chemistry(
            input_path(repository, engine_input),
            engine_input.engine,
            engine_input.conditions[0],
            SetupRequest().density,
        ),
    }


def stage_case(
    repository: str | Path,
    spec: CaseSpec,
    engine_input: EngineInput,
    run_dir: str | Path,
    request: SetupRequest | None = None
) -> tuple[dict[str, Any], list[str]]:
    """Copy one engine's input and the files it references into a new run directory.

    Files keep the layout the input expects, because the engine process runs with
    the run directory as its working directory. Chemistry changes in the request
    are then checked against chemistry.value_limits and written into the staged
    input.

    Args:
        repository: Checkout containing benchmarks/batch_chem.
        spec: Case being staged, named in error messages.
        engine_input: The engine and input to stage.
        run_dir: Destination directory, which must not exist.
        request: Optional validated client settings; see build_setup.

    Returns:
        Native setup arguments for the engine process, and warnings for settings
        that are allowed but atypical.

    Raises:
        ValueError: The request is invalid for this input, a value is outside its
            allowed range, or a referenced path leaves the input's directory.
        FileNotFoundError: The input or a file it references is missing.
        FileExistsError: The destination already exists.
        OSError: Creating the directory or copying a file fails.
    """
    setup = build_setup(engine_input, request)
    # batch_chem folder
    source = input_path(repository, engine_input).parent
    # .in, database files
    names = required_files(repository, engine_input)
    # Validate the database files
    for name in names[1:]:
        if _safe_relative(name) != name:
            raise ValueError(f"Referenced file {name!r} must be relative to the input directory")
    missing = missing_files(repository, engine_input)
    if missing:
        raise FileNotFoundError(
            f"Case {spec.name!r} is missing {', '.join(missing)} next to "
            f"{input_path(repository, engine_input)}")
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)
    for name in names:
        destination = run_dir / name
        # Databases may sit in a subdirectory of the input's directory
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, destination)
    request = request or SetupRequest()
    warnings = request.physical_warnings()
    # names[0]: .in file. Editable inputs are checked even without chemistry
    # changes, so their mineral volume fractions are checked against the porosity.
    if request.chemistry or engine_input.engine in EDITABLE_ENGINES:
        warnings += patch_chemistry(
            run_dir / names[0],
            engine_input.engine,
            setup["initial_condition"],
            request.chemistry or ChemistryRequest(),
            setup["density"],
            setup["porosity"],
        )
    return setup, warnings
