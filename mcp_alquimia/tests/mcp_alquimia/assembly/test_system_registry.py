"""System ids, written inputs and setup's temperature rule in assembly.system_registry."""

import pytest

from mcp_alquimia.assembly.render_pflotran import CONDITION_NAME
from mcp_alquimia.assembly.system_registry import SystemStore
from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN
from mcp_alquimia.requests.setup import SetupRequest

from shared_test_data import calcite_short_request

WARM_TEMPERATURE = 60.0


@pytest.fixture
def store(tmp_path):
    """An empty store writing under a temporary root."""
    return SystemStore(tmp_path / "assembled")


def test_same_request_gives_same_id_and_writes_its_input(store):
    """The id is a hash of the request; the input is written under the root."""
    first = store.assemble(calcite_short_request())
    second = store.assemble(calcite_short_request())

    system_id = first["system_id"]
    input_path = store.root / system_id / f"{system_id}.in"
    assert second["system_id"] == system_id, "same request, same id"
    assert system_id.startswith("sys-"), "system id prefix"
    assert f"CONSTRAINT {CONDITION_NAME}" in input_path.read_text(), "input written"
    assert (store.root / system_id / "system_request.json").is_file(), "request recorded"
    assert first["minerals"] == ["Calcite"] and first["gases"] == [], "what was built"
    assert set(first) == {
        "system_id", "primaries", "secondaries", "gases", "minerals", "dropped", "warnings"
    }, "only what assemble built"


def test_different_temperature_gives_different_id(store):
    """Temperature is part of the system, so it changes the id."""
    cold = store.assemble(calcite_short_request())
    warm = store.assemble(calcite_short_request(temperature=WARM_TEMPERATURE))

    assert cold["system_id"] != warm["system_id"], "two systems"
    assert "CaOH+" in warm["dropped"], "dropped species with their reason"


def test_rejected_request_writes_nothing(store):
    """A bad request raises before any file is written."""
    with pytest.raises(ValueError):
        store.assemble(calcite_short_request(minerals={"Calcite": {}}))

    assert not store.root.exists(), "nothing written"


def test_system_case_runs_on_pflotran_only(store):
    """The id resolves to a PFLOTRAN case; CrunchFlow is refused with the reason."""
    system_id = store.assemble(calcite_short_request())["system_id"]

    case = store.case(system_id, PFLOTRAN)
    with pytest.raises(ValueError) as error:
        store.case(system_id, CRUNCHFLOW)

    expected = store.root / system_id / f"{system_id}.in"
    assert case.input_for(PFLOTRAN).input_file == str(expected), "the written input"
    assert "Assembled systems run on PFloTran only" in str(error.value), "engine reason"


def test_unknown_system_id_asks_to_assemble_again(store):
    """An id from another server process is unknown and names the fix."""
    with pytest.raises(ValueError) as error:
        store.case("sys-0000000000", PFLOTRAN)

    assert "call assemble again" in str(error.value), "the fix"


def test_setup_runs_at_the_assembled_temperature(store):
    """Without a temperature, setup gets the system's, not marked as client-set."""
    system_id = store.assemble(calcite_short_request(temperature=WARM_TEMPERATURE))["system_id"]

    fitted = store.fit_request(system_id, SetupRequest(porosity=0.3))

    assert fitted.temperature == WARM_TEMPERATURE, "system temperature"
    assert fitted.porosity == 0.3, "other settings kept"
    assert fitted.model_fields_set == {"porosity"}, "temperature not client-set"


@pytest.mark.parametrize("temperature", [25.0, WARM_TEMPERATURE])
def test_setup_temperature_is_rejected_for_a_system(store, temperature):
    """Only assemble sets temperature, even when setup repeats the same value."""
    system_id = store.assemble(calcite_short_request())["system_id"]

    with pytest.raises(ValueError) as error:
        store.fit_request(system_id, SetupRequest(temperature=temperature))

    assert "temperature is set by assemble" in str(error.value), "owner named"
    assert f"call assemble again with temperature={temperature:g}" in str(error.value), (
        "the fix"
    )
