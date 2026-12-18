"""Verify the allowed and typical ranges of chemistry values a request may change."""

import pytest

from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN
from mcp_alquimia.chemistry.patch import patch_chemistry, read_chemistry
from mcp_alquimia.chemistry.value_limits import (
    check_aqueous,
    check_rate,
    check_solid_volume,
    describe_limits,
)
from mcp_alquimia.requests.setup import ChemistryRequest


@pytest.mark.parametrize(
    "constraint, value",
    [
        ("pH", 19.0),
        ("pH", -0.5),
        ("pe", 30.0),
        ("pe", -25.0),
        ("total", 0.0),
        ("total", -1e-5),
        ("free", 0.0),
        ("log", -1.0),
        ("activity", 0.0),
        ("gas", 0.0),
        ("gas", -1.0),
    ],
)
def test_values_outside_the_allowed_range_are_rejected(constraint, value):
    """A rejection names the allowed range and tells the agent not to retry."""
    with pytest.raises(
        ValueError, match="outside the allowed range.*retrying this one fails"
    ):
        check_aqueous("X", constraint, value)


@pytest.mark.parametrize(
    "constraint, value",
    [
        ("pH", 0.0),
        ("pH", 1.0),
        ("pH", 13.0),
        ("pH", 14.0),
        ("total", 2.0),
        ("free", 5.0),
        ("activity", 1.5),
        ("gas", 150.0),
    ],
)
def test_atypical_values_run_with_a_warning(constraint, value):
    """Allowed values beyond the activity models' validity return a warning."""
    assert "typical" in check_aqueous("X", constraint, value)


@pytest.mark.parametrize(
    "constraint, value",
    [
        ("pH", 2.0),
        ("pH", 7.0),
        ("pH", 12.0),
        ("total", 1e-19),
        ("total", 1.0),
        ("free", 1e-4),
        ("gas", 3.15e-4),
        ("gas", 100.0),
        ("pe", 4.0),
        ("charge", 1.0),
        ("mineral", 1.0),
    ],
)
def test_typical_values_pass_silently(constraint, value):
    """Typical values, and constraints without limits, return no warning."""
    assert check_aqueous("X", constraint, value) is None


def test_h_plus_total_may_be_negative():
    """Hydroxide counts as -1 H+, so a basic solution has a negative H+ total."""
    assert check_aqueous("H+", "total", -1e-5) is None
    assert "|total|" in check_aqueous("H+", "total", -2.0)
    with pytest.raises(ValueError):
        check_aqueous("Ca++", "total", -1e-5)


def test_pe_warns_outside_water_stability_at_the_conditions_ph():
    """The typical pe window is [-pH, 20.78 - pH]; without a pH only the allowed range applies."""
    assert check_aqueous("O2(aq)", "pe", 10.0, ph=7.0) is None
    assert "stability of water" in check_aqueous("O2(aq)", "pe", 15.0, ph=7.0)
    assert "stability of water" in check_aqueous("O2(aq)", "pe", -8.0, ph=7.0)
    assert check_aqueous("O2(aq)", "pe", 15.0) is None


def test_rates_and_solid_volume():
    """Fast rates warn; minerals and pores cannot exceed the bulk volume."""
    assert check_rate("Calcite", 1e-9) is None
    assert check_rate("Halite", 1e-40) is None
    assert "fastest measured" in check_rate("Calcite", 1e-2)
    assert check_solid_volume(0.5, 0.5) is None
    with pytest.raises(ValueError, match="exceed the bulk volume"):
        check_solid_volume(0.6, 0.5)


def test_described_limits_are_compact_json():
    """get_chemistry reports each range once, with open ends omitted."""
    limits = describe_limits()
    assert limits["pH"] == {
        "min": 0.0,
        "max": 14.0,
        "typical_min": 2.0,
        "typical_max": 12.0,
    }
    assert limits["total"] == {"above": 0.0, "typical_max": 1.0}
    assert limits["rates"] == {"above": 0.0, "typical_max": 1e-3}
    assert limits["volume_fraction"] == {
        "above": 0.0,
        "max": 1.0,
        "typical_min": 1e-3,
        "typical_max": 0.5,
    }, "volume_fraction limits should be reported for assembled minerals"
    assert limits["surface_area"] == {
        "above": 0.0,
        "typical_min": 1.0,
        "typical_max": 1e5,
    }, "surface_area limits should be reported for assembled minerals"
    assert any("H+" in note for note in limits["notes"])


def test_benchmark_defaults_are_within_typical_ranges(repository_root, tmp_path):
    """Re-submitting every benchmark's own values is accepted without warnings."""
    for path in sorted((repository_root / "benchmarks/batch_chem").glob("*/*.in")):
        engine = CRUNCHFLOW if "crunch" in path.name else PFLOTRAN
        summary = read_chemistry(path, engine, "initial", 997.16)
        request = ChemistryRequest.model_validate(
            {
                "aqueous": {
                    name: entry["value"]
                    for name, entry in summary["aqueous"].items()
                    if entry["value"] is not None
                },
                # Minerals omitted: patch_chemistry validates existing .in volume fractions against porosity
                "rates": {
                    name: value
                    for name, value in summary["rates"].items()
                    if value is not None
                },
            }
        )
        staged = tmp_path / path.name
        staged.write_text(path.read_text())
        assert patch_chemistry(staged, engine, "initial", request, 997.16, 0.5) == [], (
            path.name
        )
