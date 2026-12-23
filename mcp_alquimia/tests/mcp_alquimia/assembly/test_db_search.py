"""Database search of what primaries form, by assembly.db_search."""

import pytest

from mcp_alquimia.assembly.db_search import search_database

CALCITE_PRIMARIES = ["Ca++", "HCO3-"]
# calcite-short's complexes, written by hand from calcite-short-pflotran.in
CALCITE_SHORT_SECONDARIES = {"OH-", "CO3--", "CO2(aq)", "CaOH+", "CaHCO3+", "CaCO3(aq)"}


def test_calcite_primaries_form_calcite_short_secondaries():
    """The calcite basis forms exactly calcite-short's six complexes."""
    result = search_database(CALCITE_PRIMARIES, "secondaries", limit=200)

    assert set(result["secondaries"]) == CALCITE_SHORT_SECONDARIES, "six complexes"
    assert result["total"] == len(CALCITE_SHORT_SECONDARIES), "total counts every match"


def test_minerals_are_filtered_by_name_with_their_reaction():
    """name_contains matches case-insensitively and each name carries its reaction."""
    result = search_database(CALCITE_PRIMARIES, "minerals", name_contains="CALC")

    assert result["minerals"] == {
        "Calcite": "Calcite + H+ = Ca++ + HCO3-",
        "Monohydrocalcite": "Monohydrocalcite + H+ = Ca++ + H2O + HCO3-",
    }, "both calcium carbonates named *calc*, with hanford.dat lines 2301 and 2863"


def test_limit_cuts_names_but_not_total():
    """The limit caps the names returned; total still counts every match."""
    result = search_database(CALCITE_PRIMARIES, "minerals", limit=2)

    assert len(result["minerals"]) == 2, "two names"
    assert result["total"] > 2, "more minerals match"


def test_temperature_rule_leaves_out_species_without_data():
    """At 60 degC CaOH+, which has log K only at 25 degC, is not listed."""
    result = search_database(CALCITE_PRIMARIES, "secondaries", temperature=60.0)

    assert "CaOH+" not in result["secondaries"], "no data off 25 degC"


@pytest.mark.parametrize(
    ("primaries", "redox", "expected"),
    [
        (
            ["OH-"],
            False,
            "primaries.OH-: not a primary species of hanford.dat; it is a secondary",
        ),
        (
            ["O2(aq)"],
            False,
            "primaries.O2(aq): O2(aq) is the redox primary; set redox=true.",
        ),
        (["Xx+"], False, "primaries.Xx+: not a primary species of hanford.dat."),
    ],
)
def test_bad_primary_is_rejected_like_assemble(primaries, redox, expected):
    """Names are checked with assemble's messages, so the fix is the same."""
    with pytest.raises(ValueError) as error:
        search_database(primaries, "minerals", redox=redox)

    assert expected in str(error.value), "the assemble message"


def test_redox_forms_partner_species():
    """With redox on and O2(aq) listed, Fe+++ forms from Fe++."""
    result = search_database(["Fe++", "O2(aq)"], "secondaries", "Fe+++", redox=True)

    assert "Fe+++" in result["secondaries"], "redox partner"
