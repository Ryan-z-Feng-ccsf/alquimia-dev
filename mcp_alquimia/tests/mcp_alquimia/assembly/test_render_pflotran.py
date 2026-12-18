"""PFLOTRAN input written by assembly.render_pflotran."""

import pytest

from mcp_alquimia.assembly.pflotran_db import DEFAULT_DATABASE
from mcp_alquimia.assembly.render_pflotran import CONDITION_NAME, render_pflotran
from mcp_alquimia.assembly.spec import SystemRequest, build_spec
from mcp_alquimia.cases.catalog import absolute_input_path
from mcp_alquimia.cases.registry import PFLOTRAN, get_case
from mcp_alquimia.chemistry.input_document import InputDocument
from mcp_alquimia.chemistry.pflotran import read_pflotran

from shared_test_data import CALCITE_SHORT, CALCITE_SHORT_ASSEMBLY

SPECIES_BLOCKS = ("PRIMARY_SPECIES", "SECONDARY_SPECIES", "MINERALS")


@pytest.fixture(scope="module")
def original(repository_root):
    """calcite-short's hand-written PFLOTRAN input."""
    engine_input = get_case(CALCITE_SHORT).input_for(PFLOTRAN)
    return InputDocument.read(
        absolute_input_path(repository_root, engine_input), PFLOTRAN
    )


def assembled(**changes) -> InputDocument:
    """The rendered calcite-short assembly request, with top-level fields replaced."""
    spec = build_spec(
        SystemRequest.model_validate({**CALCITE_SHORT_ASSEMBLY, **changes})
    )
    return InputDocument(render_pflotran(spec), PFLOTRAN)


def species(document: InputDocument, block: str) -> set[str]:
    """Species names listed in one sub-block of the CHEMISTRY card."""
    lines = iter(document.render().split("END")[0].splitlines())
    next(line for line in lines if line.strip() == block)
    names = set()
    for line in lines:
        if line.strip() == "/":
            return names
        names.add(line.strip())
    raise AssertionError(f"{block} is not closed")


def chemistry_values(document: InputDocument) -> dict:
    """The initial constraint and rates read back in engine-independent units."""
    chemistry = read_pflotran(document, CONDITION_NAME)
    return {
        "aqueous": {
            name: (
                entry.constraint,
                entry.field and entry.field.value,
                entry.associated,
            )
            for name, entry in chemistry.aqueous.items()
        },
        "minerals": {
            name: (entry.volume_fraction.value, entry.surface_area.value)
            for name, entry in chemistry.minerals.items()
        },
        "rates": {name: field.value for name, field in chemistry.rates.items()},
    }


@pytest.mark.parametrize("block", SPECIES_BLOCKS)
def test_calcite_assembly_lists_calcite_short_species(original, block):
    """The rendered input lists the same species as the hand-written one."""
    assert species(assembled(), block) == species(original, block), f"{block} species"


def test_calcite_assembly_reads_back_as_calcite_short_chemistry(original):
    """read_pflotran gives the same constraints, mineral and rate as calcite-short."""
    values = chemistry_values(assembled())

    assert values == chemistry_values(original), "same chemistry after unit conversion"
    assert values["rates"] == {"Calcite": pytest.approx(1e-9)}, (
        "1e-13 mol/cm^2-sec equals 1e-9 mol/m^2/s"
    )


def test_database_is_the_packaged_file_by_absolute_path():
    """DATABASE names the packaged hanford.dat, not a subset."""
    line = next(line for line in assembled().root.lines() if line.keyword == "DATABASE")

    assert line.tokens[1] == str(DEFAULT_DATABASE), "absolute packaged path"


def test_nonisothermal_card_follows_temperature():
    """NONISOTHERMAL is written only off 25 degC."""
    assert "NONISOTHERMAL" not in render_pflotran(
        build_spec(SystemRequest.model_validate(CALCITE_SHORT_ASSEMBLY))
    ), "isothermal at 25"
    assert render_pflotran(
        build_spec(
            SystemRequest.model_validate(
                {**CALCITE_SHORT_ASSEMBLY, "temperature": 60.0}
            )
        )
    ).startswith("NONISOTHERMAL\n"), "nonisothermal at 60 degC"


def test_partner_constraints_and_gases_are_written():
    """M and G constraints name their partner; gases get a PASSIVE_GAS_SPECIES block."""
    document = assembled(
        primaries={
            "HCO3-": {"type": "G", "value": 3.5e-4, "partner": "CO2(g)"},
            "Ca++": {"type": "M", "value": 1e-5, "partner": "Calcite"},
            "H+": {"type": "Z", "value": 1e-7},
        },
        gases=["CO2(g)"],
    )

    aqueous = chemistry_values(document)["aqueous"]

    assert species(document, "PASSIVE_GAS_SPECIES") == {"CO2(g)"}, "gas block"
    assert aqueous["HCO3-"] == ("gas", 3.5e-4, "CO2(g)"), "G constraint"
    assert aqueous["Ca++"] == ("mineral", None, "Calcite"), "M constraint"
    assert aqueous["H+"] == ("charge", None, None), "Z constraint"
