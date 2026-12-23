"""Assembled PFLOTRAN inputs run in the native engine process like hand-written ones."""

from pathlib import Path

import pytest

from mcp_alquimia.assembly.render_pflotran import CONDITION_NAME, render_pflotran
from mcp_alquimia.assembly.assemble_spec import SystemRequest, build_spec
from mcp_alquimia.cases.registry import PFLOTRAN
from mcp_alquimia.requests.setup import SetupRequest

from case_runner import run_case
from run_batch_chem_case import run_batch_chem_case
from shared_test_data import (
    CALCITE_SHORT,
    CALCITE_SHORT_ASSEMBLY,
    CALCITE_SHORT_DT,
    CALCITE_SHORT_STEPS,
)

pytestmark = pytest.mark.native

ASSEMBLED_INPUT = "assembled.in"
REDOX_FE = {
    "primaries": {
        "Fe++": {"type": "T", "value": 1e-5},
        "H+": {"type": "P", "value": 7.0},
        "O2(aq)": {"type": "T", "value": 1e-4},
        "Cl-": {"type": "Z", "value": 1e-5},
    },
    "redox": True,
}
# Headers of PFLOTRAN's constraint speciation tables in <input>.out.alquimia
SPECIATION_TABLES = ("primary", "complex", "mineral")


def run_assembled(
    repository, executable, run_dir, request, max_steps, dt=CALCITE_SHORT_DT
):
    """Render a request into a new run directory and run it at the request's temperature."""
    spec = build_spec(SystemRequest.model_validate(request))
    text = render_pflotran(spec)

    def prepare(_repository, directory):
        Path(directory).mkdir()
        (Path(directory) / ASSEMBLED_INPUT).write_text(text)
        return {
            "engine": PFLOTRAN,
            "input_file": ASSEMBLED_INPUT,
            "condition_name": CONDITION_NAME,
            **SetupRequest(temperature=spec.temperature).physical(),
        }

    return run_case(
        repository,
        executable,
        run_dir,
        case=ASSEMBLED_INPUT,
        prepare_case=prepare,
        max_steps=max_steps,
        dt=dt,
        timeout=60.0,
    )


def by_name(result, field, names_key):
    """One field's history per species name."""
    names = result["metadata"][names_key]
    return {
        name: [row[field][i] for row in result["history"]]
        for i, name in enumerate(names)
    }


def speciation(path: Path) -> dict[str, list[str]]:
    """Rows of the last constraint speciation tables in a PFLOTRAN .out.alquimia file."""
    rows, table = {}, None
    for line in path.read_text().splitlines():
        words = line.split()
        if words and words[0] in SPECIATION_TABLES and len(words) > 2:
            table = words[0]
        elif not words:
            table = None
        elif (
            table
            and not words[0].startswith("-")
            and words[0] not in ("species", "[kJ/mol]")
        ):
            rows[words[0]] = words[1:]
    return rows


def test_calcite_assembly_matches_calcite_short_history(
    repository_root, engine_process_executable, tmp_path
):
    """The assembled calcite-short input reproduces the case's 250 s history."""
    assembled = run_assembled(
        repository_root,
        engine_process_executable,
        tmp_path / "assembled",
        CALCITE_SHORT_ASSEMBLY,
        CALCITE_SHORT_STEPS,
    )
    original = run_batch_chem_case(
        repository_root,
        engine_process_executable,
        tmp_path / "original",
        CALCITE_SHORT,
        PFLOTRAN,
        max_steps=CALCITE_SHORT_STEPS,
        dt=CALCITE_SHORT_DT,
    )

    assert [row["time"] for row in assembled["history"]] == [
        row["time"] for row in original["history"]
    ], "same times"
    for field, names_key in (
        ("total_mobile", "primary_names"),
        ("mineral_volume_fraction", "mineral_names"),
    ):
        expected = by_name(original, field, names_key)
        for name, values in by_name(assembled, field, names_key).items():
            assert values == pytest.approx(expected[name], rel=1e-6, abs=1e-14), (
                field,
                name,
            )
    assert [row["pH"] for row in assembled["history"]] == pytest.approx(
        [row["pH"] for row in original["history"]], rel=1e-6
    ), "same pH history"


def test_calcite_assembly_speciates_like_the_benchmark_output(
    repository_root, engine_process_executable, tmp_path
):
    """The initial speciation matches calcite-short-pflotran.in.out.alquimia."""
    run_dir = tmp_path / "assembled"
    run_assembled(
        repository_root,
        engine_process_executable,
        run_dir,
        CALCITE_SHORT_ASSEMBLY,
        max_steps=0,
    )

    rows = speciation(run_dir / f"{ASSEMBLED_INPUT}.out.alquimia")
    expected = speciation(
        repository_root
        / "benchmarks/batch_chem/pflotran/calcite-short-pflotran.in.out.alquimia"
    )

    assert set(expected) == {
        "H+",
        "Ca++",
        "HCO3-",
        "OH-",
        "CO3--",
        "CO2(aq)",
        "CaCO3(aq)",
        "CaOH+",
        "CaHCO3+",
        "Calcite",
    }, "benchmark tables were parsed"
    assert rows == expected, "same speciation rows"


def test_redox_assembly_sets_up(repository_root, engine_process_executable, tmp_path):
    """A redox system with Fe+++ formed through O2(g) sets up and reacts."""
    result = run_assembled(
        repository_root,
        engine_process_executable,
        tmp_path / "redox",
        REDOX_FE,
        max_steps=1,
    )

    primary_names = result["metadata"]["primary_names"]
    fe_total = result["final"]["total_mobile"][primary_names.index("Fe++")]

    assert primary_names == ["Cl-", "Fe++", "H+", "O2(aq)"], "basis"
    assert fe_total == pytest.approx(1e-5, rel=1e-4), "Fe total"


def test_nonisothermal_assembly_sets_up(
    repository_root, engine_process_executable, tmp_path
):
    """A 60 degC system, with CaOH+ dropped, passes PFLOTRAN's log K check."""
    result = run_assembled(
        repository_root,
        engine_process_executable,
        tmp_path / "hot",
        {**CALCITE_SHORT_ASSEMBLY, "temperature": 60.0},
        max_steps=1,
    )

    assert result["final"]["temperature"] == 60.0, "set up at 60 degC"
    assert result["final"]["pH"] is not None, "the system initialized"
