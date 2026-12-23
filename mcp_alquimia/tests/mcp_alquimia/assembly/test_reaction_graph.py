"""AND-closure, back-tracing and availability rules of assembly.reaction_graph."""

import pytest

from mcp_alquimia.assembly.reaction_graph import ReactionGraph
from mcp_alquimia.assembly.pflotran_db import load_database, parse_pflotran_database

CALCITE_BASIS = {"H2O", "H+", "HCO3-", "Ca++"}
# Secondary species of calcite-short-pflotran.in
CALCITE_SHORT_SECONDARIES = {"OH-", "CO3--", "CO2(aq)", "CaOH+", "CaHCO3+", "CaCO3(aq)"}
CA_FE_SULFATE_BASIS = {"H2O", "H+", "Ca++", "Fe++", "SO4--", "HCO3-"}
# Expected closures in database order, checked by hand against the reactions in
# hanford.dat: every reactant is in the basis or formed earlier in the same closure
# (CO3-- for Ankerite, CO2(aq) for CO2(s)).
CALCITE_GASES = ["CO2(g)", "H2O(g)"]
CALCITE_MINERALS = [
    "Aragonite",
    "Calcite",
    "CO2.6.3H2O",
    "CO2(s)",
    "H2O(s)",
    "Ice",
    "Lime",
    "Monohydrocalcite",
    "Portlandite",
    "Bogusite",
]
CA_FE_SULFATE_SECONDARIES = [
    "CO2(aq)",
    "CO3--",
    "CaCO3(aq)",
    "CaHCO3+",
    "CaOH+",
    "CaSO4(aq)",
    "Fe(OH)2(aq)",
    "Fe(OH)3-",
    "Fe(OH)4--",
    "FeCO3(aq)",
    "FeHCO3+",
    "FeOH+",
    "FeSO4(aq)",
    "H2SO4(aq)",
    "HSO4-",
    "OH-",
]
CA_FE_SULFATE_MINERALS = [
    "Anhydrite",
    "Ankerite",
    "Aragonite",
    "Bassanite",
    "CaSO4.0.5H2O(beta)",
    "Calcite",
    "CO2.6.3H2O",
    "CO2(s)",
    "H2SO4(s)",
    "Fe(OH)2",
    "FeO",
    "FeSO4",
    "Gypsum",
    "H2O(s)",
    "Ice",
    "Lime",
    "Melanterite",
    "Monohydrocalcite",
    "Portlandite",
    "Siderite",
    "Bogusite",
]


@pytest.fixture(scope="module")
def graph():
    """Graph of the packaged hanford.dat."""
    return ReactionGraph(load_database())


def test_primaries_for_traces_minerals_to_database_primaries(graph):
    """Pyrite and Calcite trace back to the primaries in their reactions."""
    assert graph.primaries_for("Pyrite") == {"HS-", "SO4--", "H+", "H2O", "Fe++"}, (
        "Pyrite"
    )
    assert graph.primaries_for("Calcite") == {"Ca++", "HCO3-", "H+"}, (
        "Calcite has no H2O"
    )


def test_primaries_for_traces_redox_partners_when_redox_is_on(graph):
    """With redox on, HS- is formed from SO4-- through O2(g), so Pyrite needs O2(aq)."""
    basis = {"H2O", "H+", "Fe++", "SO4--", "O2(aq)"}

    traced = graph.primaries_for("Pyrite", basis, redox=True)

    assert traced == {"O2(aq)", "Fe++", "H2O", "H+", "SO4--"}, "HS- is traced to O2(aq)"


def test_primaries_for_recurses_through_intermediates(graph):
    """A gas written in O2(aq) is traced through it even off redox."""
    assert graph.primaries_for("O2(g)", {"H2O", "H+"}) == {"O2(aq)"}, "O2(g) -> O2(aq)"


def test_closure_of_calcite_basis_matches_calcite_short(graph):
    """{H2O, H+, HCO3-, Ca++} forms exactly calcite-short's six complexes."""
    closure = graph.closure(CALCITE_BASIS)

    assert set(closure.secondaries) == CALCITE_SHORT_SECONDARIES, (
        "calcite-short complexes"
    )
    assert closure.gases == CALCITE_GASES, "hand-checked gases"
    assert closure.minerals == CALCITE_MINERALS, "hand-checked minerals"


def test_closure_of_ca_fe_sulfate_basis_matches_hand_checked_lists(graph):
    """Ca/Fe/SO4/HCO3 forms 16 complexes, 2 gases and 21 minerals."""
    closure = graph.closure(CA_FE_SULFATE_BASIS)

    assert closure.secondaries == CA_FE_SULFATE_SECONDARIES, "hand-checked complexes"
    assert closure.gases == CALCITE_GASES, "the same gases as calcite"
    assert closure.minerals == CA_FE_SULFATE_MINERALS, "hand-checked minerals"


def test_closure_of_hubs_alone_stays_small(graph):
    """H2O and H+ appear in most reactions but form almost nothing (AND rule)."""
    closure = graph.closure({"H2O", "H+"})

    assert closure.secondaries == ["OH-"], "only OH- is formed from water"
    # H+, OH-, H2O, and Ice
    assert len(closure.species()) == 4, "plain reachability would reach the database"


def test_closure_lists_species_in_database_order(graph):
    """Each closure list follows the file order of the database."""
    order = list(load_database().reactions)

    closure = graph.closure(CA_FE_SULFATE_BASIS)

    for names in (closure.secondaries, closure.gases, closure.minerals):
        assert names == sorted(names, key=order.index), "file order"


def test_redox_off_never_forms_the_redox_partner(graph):
    """Without O2(aq), Fe++ does not form Fe+++."""
    closure = graph.closure({"H2O", "H+", "Fe++"})

    assert "Fe+++" not in closure.secondaries, "no Fe+++ without redox"
    assert "O2(g)" not in closure.gases, "no O2(g) without redox"


def test_redox_on_forms_the_redox_partner_as_a_secondary(graph):
    """With O2(aq), Fe+++ fires through its reaction, and so do its complexes."""
    closure = graph.closure({"H2O", "H+", "Fe++"}, redox=True)

    assert "Fe+++" in closure.secondaries, "Fe+++ is a secondary"
    assert "FeOH++" in closure.secondaries, "complexes of Fe+++ follow"
    assert "FeOH+" in closure.secondaries, "complexes of Fe++ follow"
    assert "O2(g)" in closure.gases, "O2(g) is the intermediate"
    assert not [name for name in closure.species() if name.endswith("*")], (
        "starred alternatives such as O2(aq)* and Fe(OH)4-* are not formed"
    )


def test_basis_member_is_not_formed_by_its_reaction(graph):
    """A dual-role species listed as a primary stays a primary."""
    closure = graph.closure({"H2O", "H+", "Fe++", "Fe+++"}, redox=True)

    assert "Fe+++" not in closure.secondaries, "Fe+++ is in the basis"


def test_available_keeps_25_degc_only_data_at_25_degc(graph):
    """CaOH+ has log K only at 25 degC, which the isothermal case accepts."""
    available = graph.available(CALCITE_BASIS, redox=False, temperature=25.0)

    assert "CaOH+" in available.secondaries, "CaOH+ kept at 25 degC"
    assert all(name != "CaOH+" for name, _ in available.dropped), (
        "nothing dropped for CaOH+"
    )


def test_available_drops_species_without_data_at_other_temperatures(graph):
    """At 60 degC CaOH+ is dropped with the temperatures it lacks."""
    available = graph.available(CALCITE_BASIS, redox=False, temperature=60.0)

    assert "CaOH+" not in available.secondaries, "CaOH+ dropped at 60 degC"
    assert (
        "CaOH+",
        "no log K at 0, 60, 100, 150, 200, 250, 300 degC",
    ) in available.dropped, "the reason names the missing points"
    assert "Calcite" in available.minerals, "Calcite has data at every point"


def test_available_drops_species_downstream_of_a_dropped_one(tmp_path):
    """A species formed only through a reaction without data is dropped too."""
    path = tmp_path / "chain.dat"
    path.write_text(
        "'temperature points' 2 25. 60.\n'H2O' 3.0 0.0 18.0\n'H+' 9.0 1.0 1.0\n"
        "'A+' 3.0 1.0 10.0\n'null' 0 0 0\n"
        "'AOH' 2 1.0 'A+' -1.0 'H+' -1.0 500.0 3.0 0.0 27.0\n"
        "'A2OH+' 2 1.0 'AOH' 1.0 'A+' 2.0 2.5 3.0 1.0 37.0\n"
        "'null' 1 0. '0' 0. 0.\n'null' 0. 1 1. '0' 0. 0.\n'null' 0. 1 1. '0' 0. 0.\n"
        "'null' 1 0. '0' 0. 0.\n"
    )
    chain = ReactionGraph(parse_pflotran_database(path))

    available = chain.available({"H2O", "H+", "A+"}, redox=False, temperature=60.0)

    assert available.secondaries == [], "nothing forms without AOH"
    assert available.dropped == [
        ("AOH", "no log K at 60 degC"),
        ("A2OH+", "needs AOH, which was dropped"),
    ], "AOH is dropped for data, A2OH+ because it needs AOH"
