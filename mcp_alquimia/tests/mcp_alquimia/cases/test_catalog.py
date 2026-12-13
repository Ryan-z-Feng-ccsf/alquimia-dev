"""Verify database detection, listing, request overrides, and staging offline."""

import json
import re

from pydantic import ValidationError
import pytest

from mcp_alquimia.cases.catalog import (
    build_setup, get_chemistry, absolute_input_path, list_cases, stage_case)
from mcp_alquimia.cases.registry import CASES, CRUNCHFLOW, ONNX, PFLOTRAN, CaseSpec, EngineInput, get_case
from mcp_alquimia.requests.setup import SetupRequest
from mcp_alquimia.requests.time_config import TimeConfigRequest

from shared_test_data import CALCITE_CO2, CALCITE_SHORT, MICROBIAL

CASE = CaseSpec("case", (EngineInput(CRUNCHFLOW, "case.in"),))


MINIMAL_INPUT = (
    "RUNTIME\ndatabase  x.dbs\ndatabase_sweep false\nEND\n\nCondition initial\nEND\n")


def write_inputs(repository, in_text=MINIMAL_INPUT):
    """Create a minimal repository holding CASE's CrunchFlow-style input and database."""
    directory = repository / "benchmarks/batch_chem"
    directory.mkdir(parents=True)
    (directory / "case.in").write_text(in_text)
    (directory / "x.dbs").write_text("db")
    return directory


# PFLOTRAN "DATABASE ./x.dat" and CrunchFlow "database x.dbs" / "kinetic_database x.dbsx";
# whitespace after the keyword excludes "database_sweep".
DATABASE_LINE = re.compile(r"^\s*(?:kinetic_)?database\s+['\"]?([^\s'\"]+)", re.IGNORECASE)


def test_registered_cases_have_their_files(repository_root):
    """Every registered input and the databases it names sit in its benchmark directory."""
    for spec in CASES.values():
        for engine_input in spec.inputs:
            path = absolute_input_path(repository_root, engine_input)
            assert path.is_file(), (spec.name, engine_input)
            databases = [
                match.group(1)
                for line in path.read_text(errors="replace").splitlines()
                if (match := DATABASE_LINE.match(line))
            ]
            assert databases, (spec.name, engine_input)
            for name in databases:
                assert (path.parent / name).is_file(), (spec.name, engine_input, name)


def test_only_registered_names_resolve():
    """Retired cfg stems and arbitrary paths are unknown cases."""
    assert get_case(CALCITE_SHORT).name == CALCITE_SHORT
    for name in ("calcite-short-pc-pflotran", "ex8-nn-batch1", "../x", ""):
        with pytest.raises(ValueError, match="Unknown case"):
            get_case(name)


def test_engine_input_lookup():
    """A case's input is found by engine name, ignoring case; a missing engine fails."""
    spec = get_case(CALCITE_SHORT)
    assert spec.input_for(PFLOTRAN).input_file == "pflotran/calcite-short-pflotran.in"
    assert spec.input_for("crunchflow").input_file == "crunchflow/calcite-short-crunch.in"
    with pytest.raises(ValueError, match="no CrunchFlow input; available: PFloTran"):
        get_case(MICROBIAL).input_for(CRUNCHFLOW)


def test_listing_prints_defaults_once():
    """Time stepping appears once for all cases; physical defaults stay in setup's schema."""
    listing = list_cases()
    assert listing["defaults"] == {"dt": 86400.0, "max_steps": 50}
    assert set(listing) == {"defaults", "cases"}
    assert set(listing["cases"]) == set(CASES)
    # Each case is listed once with the engines that run it
    assert listing["cases"][CALCITE_SHORT] == {
        "engines": [PFLOTRAN, CRUNCHFLOW],
        "desc": get_case(CALCITE_SHORT).description,
    }
    assert listing["cases"][MICROBIAL]["engines"] == [PFLOTRAN]
    assert listing["cases"][CALCITE_CO2]["engines"] == [CRUNCHFLOW]


def test_stage_case_copies_input_and_databases(tmp_path):
    """Staging copies the input plus what it references and returns native arguments."""
    write_inputs(tmp_path)
    setup, warnings = stage_case(
        tmp_path,
        CASE.inputs[0],
        tmp_path / "runs",
        SetupRequest(aqueous_pressure=2e5)
    )
    assert warnings == []
    assert sorted(path.name for path in (tmp_path / "runs").iterdir()) == ["case.in", "x.dbs"]
    assert setup["engine"] == CRUNCHFLOW and setup["input_file"] == "case.in"
    assert setup["aqueous_pressure"] == 2e5 and setup["water_density"] == 997.16


def test_atypical_physical_settings_warn_and_impossible_ones_are_rejected(tmp_path):
    """Hot water and dense brine warn; temperatures beyond the databases are rejected."""
    write_inputs(tmp_path)
    _, warnings = stage_case(
        tmp_path,
        CASE.inputs[0],
        tmp_path / "runs",
        SetupRequest(temperature=150.0, water_density=1200.0)
    )
    assert len(warnings) == 2
    assert "temperature 150 degC is above 100" in warnings[0] and "water_density 1200" in warnings[1]
    for temperature in (-1.0, 301.0):
        with pytest.raises(ValidationError):
            SetupRequest(temperature=temperature)
    assert SetupRequest(temperature=300.0).physical_warnings()


def test_staged_chemistry_is_patched_and_benchmark_untouched(repository_root, tmp_path):
    """Chemistry changes land in the staged copy only, in each engine's own units."""
    spec = get_case(CALCITE_SHORT)
    benchmark = (repository_root / "benchmarks/batch_chem/pflotran/calcite-short-pflotran.in").read_text()
    request = SetupRequest.model_validate(
        {"chemistry": {"aqueous": {"Ca++": 1e-3}, "rates": {"Calcite": 1e-8}}})
    for engine_input in spec.inputs:
        stage_case(
            repository_root,
            engine_input,
            tmp_path / engine_input.engine,
            request
        )
    pflotran = (tmp_path / "PFloTran/calcite-short-pflotran.in").read_text()
    crunchflow = (tmp_path / "CrunchFlow/calcite-short-crunch.in").read_text()
    # PFLOTRAN reads mol/L unchanged; and mol/cm^2-sec
    assert "Ca++    0.001      T" in pflotran
    assert "RATE_CONSTANT 1e-12 mol/cm^2-sec" in pflotran
    # CrunchFlow reads mol/kg: 1e-3 mol/L / 0.99716 kg/L; and log10 rates
    assert "Ca++             0.00100284808857\n" in crunchflow
    assert "-rate  -8\n" in crunchflow
    # There is no change in original .in file
    assert (repository_root / "benchmarks/batch_chem/pflotran/calcite-short-pflotran.in").read_text() == (
        benchmark)


def test_chemistry_summary_agrees_across_engines(repository_root):
    """Both engines report the same calcite system in the same units."""
    spec = get_case(CALCITE_SHORT)
    pflotran = get_chemistry(repository_root, spec, PFLOTRAN)
    crunchflow = get_chemistry(repository_root, spec, CRUNCHFLOW)
    assert (pflotran["case"], pflotran["engine"]) == (CALCITE_SHORT, PFLOTRAN)
    assert pflotran["minerals"] == crunchflow["minerals"] == {
        "Calcite": {"volume_fraction": 0.2, "surface_area": 100.0}}
    assert pflotran["rates"] == crunchflow["rates"] == {"Calcite": 1e-9}
    assert pflotran["aqueous"]["Ca++"]["value"] == pytest.approx(
        crunchflow["aqueous"]["Ca++"]["value"], rel=1e-4)
    assert pflotran["units"]["total"] == "mol/L water"


@pytest.mark.parametrize("request_body", [
    {"input_file": "x"},    # Not in the field
    {"engine": ONNX}, # Not in the field
    {"water_density": True},
    {"water_density": "heavy"},
    {"water_density": float("nan")},
    {"water_density": float("inf")},
    {"water_density": 0},
    {"porosity": 1.5},
    {"saturation": 0},
    {"temperature": -273.15},
    {"aqueous_pressure": -1},
    {"condition_name": ""},
    {"condition_name": "x" * 256},
    {"condition_name": 1},
    {"dt": 5.0},    # Belongs to TimeConfigRequest
    {"max_steps": 2},
    {"chemistry": {"aqueous": {"Ca++": "1 mol/kg"}}},  # Numbers only, no units
    {"chemistry": {"aqueous": {"Ca++": float("nan")}}},
    {"chemistry": {"minerals": {"Calcite": {"volume_fraction": 2.0}}}},
    {"chemistry": {"minerals": {"Calcite": {"rate": 1.0}}}},
    {"chemistry": {"rates": {"Calcite": -9.0}}},   # Linear, not log10
    {"chemistry": {"species": {}}},
])
def test_invalid_requests_are_rejected(request_body):
    """Unknown, mistyped, non-finite and out-of-range fields never become a request."""
    with pytest.raises(ValidationError):
        SetupRequest.model_validate(request_body)


def test_request_defaults_fill_what_was_not_set():
    """Unset fields keep the request defaults, and the setup is JSON serializable."""
    request = SetupRequest.model_validate({"condition_name": "INITIAL", "porosity": 1})
    setup = build_setup(CASE.inputs[0], request)
    assert setup == {
        "engine": CRUNCHFLOW,
        "input_file": "case.in",
        "condition_name": "INITIAL",
        "water_density": 997.16,
        "porosity": 1,
        "temperature": 25.0,
        "aqueous_pressure": 101325.0,
        "volume": 1.0,
        "saturation": 1.0
    }
    # Only what the client set is recorded as its request
    assert request.model_dump(exclude_unset=True) == {"condition_name": "INITIAL", "porosity": 1}
    json.dumps(setup, allow_nan=False)
    assert build_setup(CASE.inputs[0]) == build_setup(CASE.inputs[0], SetupRequest())


def test_unknown_initial_condition_is_rejected():
    """Only conditions the input defines can be requested; the error lists them."""
    with pytest.raises(ValueError, match="valid: initial"):
        build_setup(CASE.inputs[0], SetupRequest(condition_name="driver_ic"))


@pytest.mark.parametrize("time_config", [
    {"dt": 0}, {"dt": -1.0}, {"dt": "5 s"}, {"dt": True}, {"dt": float("nan")},
    {"dt": float("inf")}, {"max_steps": 0}, {"max_steps": 1.5}, {"max_steps": True},
    {"timestep": 5.0},
])
def test_invalid_time_configs_are_rejected(time_config):
    """Unknown, mistyped, non-finite and out-of-range time fields never become a request."""
    with pytest.raises(ValidationError):
        TimeConfigRequest.model_validate(time_config)


def test_time_config_overrides_only_what_was_set():
    """Omitted time fields are left to the session's current values."""
    assert TimeConfigRequest().overrides() == {}
    assert TimeConfigRequest(dt=2.5).overrides() == {"dt": 2.5}
    assert TimeConfigRequest.model_validate_json('{"max_steps": 3}').model_dump_json() == (
        '{"dt":null,"max_steps":3}')
