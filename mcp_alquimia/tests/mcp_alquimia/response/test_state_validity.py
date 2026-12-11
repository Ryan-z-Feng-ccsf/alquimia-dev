"""Warnings for engine output that is impossible or known to be frozen."""

from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN
from mcp_alquimia.response.state_validity import state_warnings

METADATA = {"primary_names": ["H+", "Ca++"], "mineral_names": ["Calcite"]}
RAW = {
    "total_mobile": [1.0e-03, 1.0e-04],
    "mineral_volume_fraction": [0.2],
    "mineral_saturation_index": [0.5],
    "mineral_reaction_rate": [-1.0e-08],
    "primary_free_ion_concentration": [5.0e-04, 9.0e-05],
    "primary_activity_coeff": [0.99, 0.96],
}


def test_consistent_state_has_no_warnings():
    """A normal state gives no warnings on either engine."""
    assert state_warnings(RAW, METADATA, PFLOTRAN) == []
    crunch = {
        **RAW,
        "mineral_saturation_index": [-0.3],
        "primary_activity_coeff": [-0.01, -0.04],
    }
    assert state_warnings(crunch, METADATA, CRUNCHFLOW) == []


def test_pflotran_total_at_floor_is_frozen():
    """PFLOTRAN restores totals at or below 1e-40 after every step, so they never change.

    A negative H+ total is valid chemistry; it is flagged because the clamp in RStep
    (reaction.F90) also catches negative totals and freezes them, not for its sign.
    """
    for total_mobile in (0.0, 1.0e-40, -1.0e-05):
        warnings = state_warnings(
            {**RAW, "total_mobile": [total_mobile, 1.0e-04]}, METADATA, PFLOTRAN
        )
        assert len(warnings) == 1
        assert "does not update aqueous_total.H+" in warnings[0]
        assert "cannot be negative" not in warnings[0]


def test_crunchflow_negative_h_total_is_legitimate():
    """A negative H+ component total is valid chemistry (alkaline water) on CrunchFlow."""
    raw = {
        **RAW,
        "total_mobile": [-4.3e-06, 1.0e-04],
        "mineral_saturation_index": [-0.3],
        "primary_activity_coeff": [-0.01, -0.04],
    }
    assert state_warnings(raw, METADATA, CRUNCHFLOW) == []


def test_nonpositive_activity_or_free_ion_with_a_total_is_flagged():
    """gamma <= 0, or no free ion while the total is positive, is impossible."""
    raw = {**RAW, "primary_activity_coeff": [0.99, 0.0]}
    assert "activity coefficient" in state_warnings(raw, METADATA, PFLOTRAN)[0]
    raw = {**RAW, "primary_free_ion_concentration": [5.0e-04, 0.0]}
    assert "free Ca++" in state_warnings(raw, METADATA, PFLOTRAN)[0]


def test_pflotran_immobile_zeros_are_not_flagged():
    """PFLOTRAN sets free ion and gamma to 0 for immobile species by definition."""
    metadata = {**METADATA, "primary_names": ["H+", "Ca++", ">Site"]}
    raw = {
        **RAW,
        "total_mobile": [1.0e-03, 1.0e-04, 0.5],
        "primary_free_ion_concentration": [5.0e-04, 9.0e-05, 0.0],
        "primary_activity_coeff": [0.99, 0.96, 0.0],
    }
    assert state_warnings(raw, metadata, PFLOTRAN) == []


def test_absent_undersaturated_mineral_cannot_dissolve():
    """A dissolution rate for a mineral that is gone is not reliable."""
    raw = {**RAW, "mineral_volume_fraction": [0.0], "mineral_saturation_index": [0.1]}
    assert "mineral_rate.Calcite" in state_warnings(raw, METADATA, PFLOTRAN)[0]
    raw = {
        **RAW,
        "mineral_volume_fraction": [0.0],
        "mineral_reaction_rate": [0.0],
        "mineral_saturation_index": [0.1],
    }
    assert state_warnings(raw, METADATA, PFLOTRAN) == []


def test_negative_total_is_impossible_except_for_signed_components():
    """Only components used with negative coefficients, such as H+ and O2(aq), may have
    a negative total; a negative Ca++ total is an engine error on any engine."""
    raw = {
        **RAW,
        "total_mobile": [1.0e-03, -1.0e-06],
        "mineral_saturation_index": [-0.3],
        "primary_activity_coeff": [-0.01, -0.04],
    }
    warnings = state_warnings(raw, METADATA, CRUNCHFLOW)
    assert warnings == [
        "aqueous_total.Ca++ is -1e-06, which cannot be negative: this state is not reliable."
    ]
    metadata = {**METADATA, "primary_names": ["H+", "O2(aq)"]}
    raw = {**raw, "total_mobile": [-1.0e-05, -2.0e-04]}
    assert state_warnings(raw, metadata, CRUNCHFLOW) == []


def test_negative_amounts_are_impossible():
    """Sorbed totals, volume fractions, gas pressures and free ions cannot be negative."""
    metadata = {**METADATA, "gas_names": ["CO2(g)"]}
    raw = {
        **RAW,
        "total_immobile": [0.0, -1.0e-03],
        "mineral_volume_fraction": [-0.01],
        "mineral_saturation_index": [0.5],
        "gas_partial_pressure": [-1.0e-06],
        "primary_free_ion_concentration": [-5.0e-04, 9.0e-05],
    }
    warnings = " ".join(state_warnings(raw, metadata, PFLOTRAN))
    for field in (
        "immobile_total.Ca++",
        "mineral_volume_fraction.Calcite",
        "gas_partial_pressure.CO2(g)",
        "free_ion_concentration.H+",
    ):
        assert f"{field} is" in warnings and "cannot be negative" in warnings


def test_signed_mineral_values_are_not_flagged():
    """Negative mineral rates (dissolution) and saturation indices are valid."""
    raw = {
        **RAW,
        "mineral_reaction_rate": [-1.0e-07],
        "mineral_saturation_index": [1.0e-03],
    }
    assert state_warnings(raw, METADATA, PFLOTRAN) == []
