"""Describe registered cases and stage one engine's input for an engine process.

Cases are defined in cases.registry. Staging copies the input's benchmark
directory, so the databases it names come along, and chemistry changes are
written into the staged copy, never into the benchmark.
"""

from collections.abc import Mapping
from pathlib import Path
import shutil
from typing import Any

from ..chemistry.input_document import EDITABLE_ENGINES
from ..chemistry.patch import patch_chemistry, read_chemistry
from ..chemistry.value_limits import describe_limits
from ..requests.setup import ChemistryRequest, SetupRequest
from ..utils.paths import BATCH_CHEM_DIR
from ..utils.units import CHEMISTRY_UNITS
from .registry import CASES, CaseSpec, EngineInput


def absolute_input_path(repository: str | Path, engine_input: EngineInput) -> Path:
    """Absolute path of an engine input; an assembled system's is already absolute."""
    path = Path(engine_input.input_file)
    if not path.is_absolute():
        path = Path(repository) / BATCH_CHEM_DIR / path
    return path.resolve()


def list_cases(cases: Mapping[str, CaseSpec] = CASES) -> dict[str, Any]:
    """Describe the cases compactly: shared defaults once, then each case.

    Physical defaults are not repeated here; setup's request schema shows them.

    Args:
        cases: Cases to describe, keyed by name.

    Returns:
        "defaults" (dt in s, max_steps) and "cases" (each case's engines and
        description, "desc").
    """
    return {
        "defaults": {"dt": CaseSpec.dt, "max_steps": CaseSpec.max_steps},
        "cases": {
            spec.name: {
                "engines": [engine_input.engine for engine_input in spec.inputs],
                "desc": spec.description,
            }
            for spec in cases.values()
        },
    }

# TODO: future extension
def _condition(engine_input: EngineInput, request: SetupRequest | None) -> str:
    """The requested initial condition, or the input's default.

    Raises:
        ValueError: The requested condition is not defined by the input.
    """
    condition_name = (
        request.condition_name if request and request.condition_name else None
    )
    if condition_name is None:
        return engine_input.conditions[0]
    if condition_name.lower() not in (name.lower() for name in engine_input.conditions):
        raise ValueError(
            f"Unknown initial condition {condition_name!r} for {engine_input.engine}; "
            f"valid: {', '.join(engine_input.conditions)}"
        )
    return condition_name


def build_setup(
    engine_input: EngineInput, request: SetupRequest | None = None
) -> dict[str, Any]:
    """Turn a validated request into native setup arguments for one engine input.

    Args:
        engine_input: The engine and input to set up.
        request: Optional validated settings; its defaults apply when omitted.
            Physical settings are water_density (kg/m^3), porosity, temperature
            (degC), aqueous_pressure (Pa), volume (m^3) and saturation;
            condition_name names a condition in the input.

    Returns:
        The engine, input file name, initial condition, and the six numeric settings.

    Raises:
        ValueError: The requested initial condition is not defined by the input.
    """
    request = request or SetupRequest()
    return {
        "engine": engine_input.engine,
        "input_file": Path(engine_input.input_file).name,
        "condition_name": _condition(engine_input, request),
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
            absolute_input_path(repository, engine_input),
            engine_input.engine,
            engine_input.conditions[0],
            SetupRequest().water_density,
        ),
    }


def stage_case(
    repository: str | Path,
    engine_input: EngineInput,
    run_dir: str | Path,
    request: SetupRequest | None = None
) -> tuple[dict[str, Any], list[str]]:
    """Copy one engine input's benchmark directory into a new run directory.

    The whole directory is copied so the input finds its databases at the paths
    it names, because the engine process runs with the run directory as its
    working directory. Chemistry changes in the request are then checked against
    chemistry.value_limits and written into the staged input.

    Args:
        repository: Checkout containing benchmarks/batch_chem.
        engine_input: The engine and input to stage.
        run_dir: Destination directory, which must not exist.
        request: Optional validated client settings; see build_setup.

    Returns:
        Native setup arguments for the engine process, and warnings for settings
        that are allowed but atypical.

    Raises:
        ValueError: The request is invalid for this input, or a value is outside
            its allowed range.
        FileExistsError: The destination already exists.
        OSError: The input's directory is missing or copying fails.
    """
    setup = build_setup(engine_input, request)
    run_dir = Path(run_dir).resolve()
    shutil.copytree(absolute_input_path(repository, engine_input).parent, run_dir)
    request = request or SetupRequest()
    warnings = request.physical_warnings()
    # Editable inputs are checked even without chemistry changes, so their
    # mineral volume fractions are checked against the porosity.
    if request.chemistry or engine_input.engine in EDITABLE_ENGINES:
        warnings += patch_chemistry(
            run_dir / setup["input_file"],
            engine_input.engine,
            setup["condition_name"],
            request.chemistry or ChemistryRequest(),
            setup["water_density"],
            setup["porosity"],
        )
    return setup, warnings
