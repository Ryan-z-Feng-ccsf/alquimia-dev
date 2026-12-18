"""Parsing of PFLOTRAN thermodynamic databases by assembly.pflotran_db."""

import pytest

from mcp_alquimia.assembly.pflotran_db import (
    DEFAULT_DATABASE,
    MISSING_LOG_K,
    default_database,
    parse_pflotran_database,
)

# Lines per section of hanford.dat, and how many of them the parser moves to ignored
# (starred entries, plus Rock(s), the one reaction without reactants)
HANFORD_COUNTS = {"secondary": (1764, 9), "gas": (95, 2), "mineral": (1471, 13)}
IGNORED_REASONS = {
    "Halite*": "alternative database entry; use Halite",
    "CSH*": "alternative database entry",
    "CO2(aq)*": "alternative database entry; use CO2(aq)",
    "Rock(s)": "placeholder with no reactants",
}


def test_default_database_counts_every_section():
    """Kept plus ignored entries add up to the line counts of each hanford.dat section."""
    db = default_database()

    assert (len(db.primaries), "CO2(aq)*" in db.ignored) == (119, True), (
        "120 primary lines (H2O included), CO2(aq)* ignored"
    )
    for kind, (lines, left_out) in HANFORD_COUNTS.items():
        assert len(db.of_kind(kind)) == lines - left_out, f"{kind} count"
    assert len(db.ignored) == 1 + sum(
        left_out for _, left_out in HANFORD_COUNTS.values()
    ), "the ignored primary plus the ignored reactions"
    assert len(db.surface_complexes) == 125, "surface complexes keep repeated names"
    assert db.temperatures == (0.0, 25.0, 60.0, 100.0, 150.0, 200.0, 250.0, 300.0), (
        "temperature points from the header"
    )


def test_starred_and_placeholder_entries_are_ignored_with_a_reason():
    """Starred alternatives and reactions without reactants leave the database with a reason."""
    db = default_database()

    for name, reason in IGNORED_REASONS.items():
        assert db.ignored.get(name) == reason, f"reason for {name}"
        assert name not in db.reactions and name not in db.primaries, f"{name} removed"
    assert not any(name.endswith("*") for name in [*db.primaries, *db.reactions]), (
        "no starred name is kept"
    )


def test_no_kept_reaction_uses_an_ignored_entry():
    """Removing ignored entries changes no other reaction."""
    db = default_database()

    used = {
        reactant for reaction in db.reactions.values() for reactant in reaction.stoich
    }

    assert not used & set(db.ignored), "a kept reaction would lose a reactant"


def test_default_database_is_parsed_once_with_an_absolute_path():
    """default_database caches one parse of the packaged file."""
    db = default_database()

    assert default_database() is db, "default_database should be cached"
    assert db.path == DEFAULT_DATABASE and db.path.is_absolute(), (
        "packaged absolute path"
    )


@pytest.mark.parametrize("name", ["Fe+++", "HS-", "O2(g)"])
def test_dual_role_species_keep_both_records(name):
    """A name that is a primary and also has a reaction keeps both records."""
    db = default_database()

    assert name in db.primaries, f"{name} primary record"
    assert name in db.reactions, f"{name} reaction record"


def test_reactions_are_read_with_their_fields():
    """Secondary, gas and mineral lines keep coefficients, log K and properties."""
    db = default_database()
    fe3 = db.reactions["Fe+++"]
    calcite = db.reactions["Calcite"]

    assert fe3.stoich == {"H2O": -0.5, "O2(g)": 0.25, "Fe++": 1.0, "H+": 1.0}, (
        "Fe+++ stoich"
    )
    assert (fe3.a0, fe3.charge, fe3.molar_weight) == (9.0, 3.0, 55.847), (
        "Fe+++ properties"
    )
    assert db.reactions["O2(g)"].stoich == {"O2(aq)": 1.0}, "O2(g) is written in O2(aq)"
    assert calcite.molar_volume == 36.934 and calcite.log_k[1] == 1.8487, (
        "Calcite values"
    )


def test_missing_log_k_is_kept_as_read():
    """CaOH+ has data only at 25 degC; the other points stay 500."""
    log_k = default_database().reactions["CaOH+"].log_k

    assert log_k[1] == 12.85, "25 degC log K"
    assert [value for i, value in enumerate(log_k) if i != 1] == [MISSING_LOG_K] * 7, (
        "other points are 500"
    )


def test_fortran_exponents_and_trailing_references_are_parsed(tmp_path):
    """500.d0 reads as 500 and a trailing source reference is ignored."""
    path = tmp_path / "tiny.dat"
    path.write_text(
        "'temperature points' 2 25. 60.\n'H2O' 3.0 0.0 18.0153\n'A+' 3.0 1.0 10.0\n"
        "'null' 0 0 0\n'AOH' 2 1.0 'A+' -1.0 'H+' 500.d0 -1.d0 3.0 0.0 27.0 'ref'\n"
        "'null' 1 0. '0' 0. 0. 0.\n'null' 0. 1 1. '0' 0. 0. 0.\n'null' 0. 1 1. '0' 0. 0. 0.\n"
        "'null' 1 0. '0' 0. 0. 0.\n"
    )

    db = parse_pflotran_database(path)

    assert db.reactions["AOH"].log_k == (500.0, -1.0), "Fortran d exponents"
    assert db.reactions["AOH"].molar_weight == 27.0, "trailing reference ignored"


def test_malformed_line_names_file_and_line(tmp_path):
    """A truncated reaction is reported with its file and line number."""
    path = tmp_path / "bad.dat"
    path.write_text(
        "'temperature points' 2 25. 60.\n'H2O' 3.0 0.0 18.0\n'null' 0 0 0\n"
        "'AOH' 2 1.0 'A+'\n"
    )

    with pytest.raises(ValueError, match="bad.dat:4"):
        parse_pflotran_database(path)
