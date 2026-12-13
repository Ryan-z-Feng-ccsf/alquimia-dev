"""Shape raw engine snapshots into the compact, name-keyed client contract."""

import math

import pytest

from mcp_alquimia.cases.registry import CRUNCHFLOW, ONNX, PFLOTRAN
from mcp_alquimia.response.contract import (
    shape_react,
    shape_setup,
    shape_metadata,
    shape_speciation,
    to_json,
)
from mcp_alquimia.utils.units import RESPONSE_UNITS

from shared_test_data import CALCITE_SHORT

METADATA = {
    "primary_names": ["H+", "HCO3-", "Ca++"],
    "mineral_names": ["Calcite"],
    "gas_names": [],
    "aqueous_kinetic_names": [],
}
# PFLOTRAN calcite-vf after one day; saturation index is Q/K on this engine.
RAW = {
    "total_mobile": [0.009137804638908734, 0.010862200452877968, 0.0008621981879584278],
    "total_immobile": [],
    "mineral_volume_fraction": [0.19996815567537513],
    "mineral_saturation_index": [3.9154135941394186e-07],
    "mineral_reaction_rate": [-9.999996084586408e-08],
    "gas_partial_pressure": [],
    "aqueous_kinetic_rate": [],
    "primary_free_ion_concentration": [
        5.26040447985728e-05,
        8.724590877868687e-05,
        1.7313015690971205e-05,
    ],
    "primary_activity_coeff": [
        0.9905888062961905,
        0.9904633342822856,
        0.962573725367175,
    ],
    "time": 4320000,
    "total_steps": 50,
    "pH": 5.613082397032818,
    "temperature": 25,
    "porosity": 0.5,
}


def test_state_is_keyed_by_name_and_rounded():
    """Vectors become name maps; values keep 6 significant digits and pH 3 decimals."""
    assert shape_metadata(RAW, METADATA, PFLOTRAN) == {
        "pH": 5.613,
        "temperature": 25,
        "porosity": 0.5,
        "aqueous_total": {"H+": 0.00913780, "HCO3-": 0.0108622, "Ca++": 0.000862198},
        "mineral_volume_fraction": {"Calcite": 0.199968},
        "mineral_saturation_index": {"Calcite": -6.40722},
        "mineral_rate": {"Calcite": -1.0e-07},
    }


def test_saturation_index_and_activity_use_common_scales():
    """PFLOTRAN's Q/K becomes log10; CrunchFlow's ln(gamma) becomes gamma."""
    crunch = {
        **RAW,
        "mineral_saturation_index": [-6.41355951974054],
        "primary_activity_coeff": [-0.00947332978184034, 0.0, -0.03821610519789636],
    }
    state = shape_metadata(crunch, METADATA, CRUNCHFLOW)
    assert state["mineral_saturation_index"] == {"Calcite": -6.41356}
    speciation = shape_speciation(
        {"state": crunch, "metadata": METADATA, "engine": CRUNCHFLOW}
    )
    assert speciation["activity_coefficient"]["H+"] == pytest.approx(0.990571, rel=1e-6)
    assert speciation["activity_coefficient"]["HCO3-"] == 1.0  # ln(gamma) of 0


def test_provided_zero_is_kept():
    """A computed 0 is a result, not a missing value."""
    state = shape_metadata({**RAW, "mineral_reaction_rate": [0.0]}, METADATA, PFLOTRAN)
    assert state["mineral_rate"] == {"Calcite": 0.0}
    assert "unavailable" not in state


def test_unprovided_field_is_null_with_reason_not_zero():
    """An engine that sizes but never fills a vector gets null and a reason."""
    metadata = {**METADATA, "aqueous_kinetic_names": ["A(aq) <-> B(aq)"]}
    state = shape_metadata({**RAW, "aqueous_kinetic_rate": [0.0]}, metadata, PFLOTRAN)
    assert state["aqueous_kinetic_rate"] is None
    assert (
        "the engine's Alquimia interface does not report aqueous kinetic rates"
        in state["unavailable"]["aqueous_kinetic_rate"]
    )


def test_gases_are_named_when_the_engine_reports_them():
    """Gas partial pressures are keyed by gas name; no gases means no key."""
    metadata = {**METADATA, "gas_names": ["CO2(g)"]}
    state = shape_metadata(
        {**RAW, "gas_partial_pressure": [4.91170224084299e-06]}, metadata, CRUNCHFLOW
    )
    assert state["gas_partial_pressure"] == {"CO2(g)": 4.9117e-06}
    assert "gas_partial_pressure" not in shape_metadata(RAW, METADATA, PFLOTRAN)


def test_ph_minus_100_is_null_with_reason():
    """The engines' -100 for no H+ is not a pH."""
    state = shape_metadata({**RAW, "pH": -100}, METADATA, PFLOTRAN)
    assert state["pH"] is None
    assert "not a primary species" in state["unavailable"]["pH"]


def test_onnx_has_null_ph_and_auxiliary_with_reasons():
    """ONNX reports no pH and no auxiliary output; both are null with reasons."""
    raw = {
        key: RAW[key]
        for key in (
            "total_mobile",
            "total_immobile",
            "mineral_volume_fraction",
            "time",
            "total_steps",
            "temperature",
            "porosity",
        )
    }
    state = shape_metadata({**raw, "pH": None}, METADATA, ONNX)
    assert state["pH"] is None and state["mineral_saturation_index"] is None
    assert set(state["unavailable"]) == {
        "pH",
        "mineral_saturation_index",
        "mineral_rate",
    }


def test_zero_q_over_k_is_null_with_reason():
    """log10 of a PFLOTRAN Q/K of 0 is undefined, so that mineral's index is null."""
    state = shape_metadata(
        {**RAW, "mineral_saturation_index": [0.0]}, METADATA, PFLOTRAN
    )
    assert state["mineral_saturation_index"] == {"Calcite": None}
    assert "mineral_saturation_index.Calcite" in state["unavailable"]


def test_crunchflow_minus_500_saturation_index_is_null_with_reason():
    """CrunchFlow's -500 marks a mineral with no saturation index, not a value."""
    state = shape_metadata(
        {**RAW, "mineral_saturation_index": [-500.0]}, METADATA, CRUNCHFLOW
    )
    assert state["mineral_saturation_index"] == {"Calcite": None}
    assert "monod" in state["unavailable"]["mineral_saturation_index.Calcite"]


def test_empty_groups_are_omitted():
    """Mineral-free cases send no mineral groups."""
    raw = {
        **RAW,
        "mineral_volume_fraction": [],
        "mineral_saturation_index": [],
        "mineral_reaction_rate": [],
    }
    state = shape_metadata(raw, {**METADATA, "mineral_names": []}, PFLOTRAN)
    assert set(state) == {"pH", "temperature", "porosity", "aqueous_total"}


def test_only_false_functionality_flags_follow_their_field():
    """A false flag says the engine ignores that setting; true flags are omitted."""
    metadata = {
        **METADATA,
        "functionality": {
            "temperature_dependent": False,
            "pressure_dependent": False,
            "porosity_update": True,
        },
    }
    state = shape_metadata(RAW, metadata, PFLOTRAN)
    assert list(state)[:5] == [
        "pH",
        "temperature",
        "temperature_dependent",
        "pressure_dependent",
        "porosity",
    ]
    assert state["temperature_dependent"] is False
    assert "porosity_update" not in state
    all_true = {key: True for key in metadata["functionality"]}
    assert shape_metadata(RAW, {**METADATA, "functionality": all_true}, PFLOTRAN) == (
        shape_metadata(RAW, METADATA, PFLOTRAN)
    )


def test_react_response_reports_this_call_and_cumulative_steps():
    """Steps and dt are this call's; time and total_steps count from initialization."""
    response = shape_react(
        {
            "state": RAW,
            "metadata": METADATA,
            "engine": PFLOTRAN,
            "dt": 86400.0,
            "max_steps": 10,
        }
    )
    assert response == {
        "time": 4320000,
        "total_steps": 50,
        "steps": 10,
        "dt": 86400.0,
        "state": shape_metadata(RAW, METADATA, PFLOTRAN),
    }


def test_react_response_warns_about_a_frozen_pflotran_total():
    """A PFLOTRAN total at or below 1e-40 cannot change, and the response says so."""
    raw = {**RAW, "total_mobile": [-1.0e-05, 2.7e-05, 2.7e-05]}
    response = shape_react(
        {
            "state": raw,
            "metadata": METADATA,
            "engine": PFLOTRAN,
            "dt": 1.0,
            "max_steps": 1,
        }
    )
    assert len(response["warnings"]) == 1
    assert "does not update aqueous_total.H+" in response["warnings"][0]
    assert "can be valid chemistry" in response["warnings"][0]


def test_setup_response_hides_engine_internals_and_sends_units():
    """The staged engine, input file and condition stay server-side.

    Units and the initial state are sent.
    """
    response = shape_setup(
        {
            "session_id": "abc",
            "case": CALCITE_SHORT,
            "engine": PFLOTRAN,
            "setup": {
                "engine": PFLOTRAN,
                "input_file": "/runs/abc/calcite-short-pflotran.in",
                "condition_name": "initial",
                "water_density": 997.16,
                "temperature": 25.0,
            },
            "time_config": {"dt": 86400.0, "max_steps": 10},
            "state": RAW,
            "metadata": METADATA,
        }
    )
    assert response == {
        "session_id": "abc",
        "case": CALCITE_SHORT,
        "engine": PFLOTRAN,
        "settings": {"water_density": 997.16, "temperature": 25.0},
        "time_config": {"dt": 86400.0, "max_steps": 10},
        "units": RESPONSE_UNITS,
        "state": shape_metadata(RAW, METADATA, PFLOTRAN),
    }


def test_setup_response_sends_warnings_only_when_present():
    """Warnings about atypical settings reach the client; an empty list is omitted."""
    result = {
        "session_id": "abc",
        "case": "c",
        "engine": PFLOTRAN,
        "setup": {},
        "time_config": {},
        "state": RAW,
        "metadata": METADATA,
    }
    assert "warnings" not in shape_setup({**result, "warnings": []})
    assert shape_setup({**result, "warnings": ["pH 13"]})["warnings"] == ["pH 13"]


def test_speciation_is_keyed_and_skips_defined_zeros():
    """Free ions and gammas are keyed by species; PFLOTRAN immobile zeros are left out."""
    metadata = {**METADATA, "primary_names": ["H+", "HCO3-", "Ca++", ">SiteOH"]}
    raw = {
        **RAW,
        "total_mobile": RAW["total_mobile"] + [0.0],
        "primary_free_ion_concentration": RAW["primary_free_ion_concentration"] + [0.0],
        "primary_activity_coeff": RAW["primary_activity_coeff"] + [0.0],
    }
    response = shape_speciation(
        {"state": raw, "metadata": metadata, "engine": PFLOTRAN}
    )
    assert response["time"] == 4320000
    assert list(response["free_ion_concentration"]) == ["H+", "HCO3-", "Ca++"]
    assert response["activity_coefficient"]["Ca++"] == 0.962574


def test_onnx_speciation_is_null_with_reason():
    """ONNX reports no speciation."""
    raw = {"time": 0, "total_mobile": [1.0]}
    response = shape_speciation({"state": raw, "metadata": METADATA, "engine": ONNX})
    assert response["free_ion_concentration"] is None
    assert set(response["unavailable"]) == {
        "free_ion_concentration",
        "activity_coefficient",
    }


def test_vector_and_name_lengths_must_agree():
    """A mismatched vector is an error instead of mislabelled species."""
    with pytest.raises(ValueError):
        shape_metadata({**RAW, "total_mobile": [1.0]}, METADATA, PFLOTRAN)


def test_json_is_compact_and_finite():
    """Responses carry no whitespace and reject NaN."""
    assert to_json({"a": [1, 2]}) == '{"a":[1,2]}'
    with pytest.raises(ValueError):
        to_json({"a": float("nan")})
    assert math.isfinite(
        shape_metadata(RAW, METADATA, PFLOTRAN)["mineral_rate"]["Calcite"]
    )
