"""Which auxiliary output each engine provides, and its conversion to common units.

Alquimia allocates its auxiliary output vectors zero-filled, so a field an engine
never fills reads as 0, the same as a computed 0. The MCP therefore reports such a
field as null with a reason instead of passing the zeros on. Engines that do fill a
field do not all use the same scale; normalize_auxiliary converts them to one.

Checked against the engines' GetAuxiliaryOutput (alquimia/*_alquimia_interface.*):
    * PFLOTRAN declares no gases (num_gases = 0), leaves aqueous_kinetic_rate unset,
      reports the saturation index as Q/K, and sets the free ion and activity
      coefficient of immobile species to 0 by definition.
    * CrunchFlow leaves aqueous_kinetic_rate unset and reports activity coefficients
      as ln(gamma); its saturation index is already log10(Q/K), but is -500 for
      monod or irreversible minerals (reactionTope.F90), which have none.
    * ONNX surrogate models fill no auxiliary output; the engine process sends none.
"""

import math
from typing import Any

from ..cases.registry import CRUNCHFLOW, ONNX, PFLOTRAN

# pH reported by the engines when H+ is not a primary species.
PH_UNAVAILABLE_BELOW = -50.0
# CrunchFlow's saturation index for minerals without one (monod, irreversible).
CRUNCHFLOW_NO_SATURATION_INDEX = -500.0

# Raw snapshot vectors carrying auxiliary output.
AUXILIARY_VECTORS = (
    "aqueous_kinetic_rate",
    "mineral_saturation_index",
    "mineral_reaction_rate",
    "primary_free_ion_concentration",
    "primary_activity_coeff",
    "gas_partial_pressure",
)

_KINETIC_RATE_UNSET = (
    "the engine's Alquimia interface does not report aqueous kinetic rates"
)
_ONNX_NONE = "ONNX surrogate models report no auxiliary output"

# Raw vector -> reason, for vectors an engine sizes but never fills.
_UNPROVIDED = {
    PFLOTRAN: {"aqueous_kinetic_rate": _KINETIC_RATE_UNSET},
    CRUNCHFLOW: {"aqueous_kinetic_rate": _KINETIC_RATE_UNSET},
    ONNX: {vector: _ONNX_NONE for vector in AUXILIARY_VECTORS},
}


def unprovided_reason(engine: str, vector: str, raw: dict[str, Any]) -> str | None:
    """Why an engine's auxiliary vector holds no real values, or None if it does.

    Args:
        engine: Engine name as list_cases gives it (PFloTran, CrunchFlow, ONNX).
        vector: Raw snapshot key from AUXILIARY_VECTORS.
        raw: Engine snapshot; a vector missing from it is unprovided.
    """
    reason = _UNPROVIDED.get(engine, {}).get(vector)
    if reason is None and vector not in raw:
        reason = "the engine did not report it"
    return reason


def ph_unavailable_reason(engine: str, ph: float | None) -> str | None:
    """Why pH is not available, or None when the engine's pH is a real value."""
    if ph is None:
        return (
            "ONNX surrogate models report no pH" if engine == ONNX else "not reported"
        )
    if ph < PH_UNAVAILABLE_BELOW:
        return "H+ is not a primary species in this case (the engine reports -100)"
    return None


def saturation_index_null_reason(engine: str) -> str:
    """Why one mineral's saturation index is null after normalize_auxiliary."""
    if engine == CRUNCHFLOW:
        return "the mineral's rate law (monod or irreversible) has no saturation index"
    return "Q/K is 0 (a species in the reaction is absent), so log10 is undefined"


def normalize_auxiliary(
    raw: dict[str, Any], engine: str
) -> dict[str, list[float | None]]:
    """Convert an engine's auxiliary vectors to the units in RESPONSE_UNITS.

    Saturation index becomes log10(Q/K) and activity coefficients become gamma.
    A PFLOTRAN Q/K of 0 (a species in the mineral's reaction is absent) has no
    log10 and becomes None, as does CrunchFlow's -500 for minerals without a
    saturation index.

    Args:
        raw: Engine snapshot holding the AUXILIARY_VECTORS it reports.
        engine: Engine name as list_cases gives it.

    Returns:
        The vectors present in raw, keyed by their raw names, in common units.
    """
    # PFloTran returns Q/K
    vectors = {key: list(raw[key]) for key in AUXILIARY_VECTORS if key in raw}
    if engine == PFLOTRAN and "mineral_saturation_index" in vectors:
        vectors["mineral_saturation_index"] = [
            math.log10(ratio) if ratio > 0 else None
            for ratio in vectors["mineral_saturation_index"]
        ]

    # Without a saturation index
    if engine == CRUNCHFLOW and "mineral_saturation_index" in vectors:
        vectors["mineral_saturation_index"] = [
            None if index <= CRUNCHFLOW_NO_SATURATION_INDEX else index
            for index in vectors["mineral_saturation_index"]
        ]

    # CrunFlow returns log(gamma)
    if engine == CRUNCHFLOW and "primary_activity_coeff" in vectors:
        vectors["primary_activity_coeff"] = [
            math.exp(log_gamma) for log_gamma in vectors["primary_activity_coeff"]
        ]
    return vectors


def defined_zero_species_indices(raw: dict[str, Any], engine: str) -> set[int]:
    """Indices of primary species whose free ion and activity are 0 by definition.

    PFLOTRAN sets both to 0 for immobile species; such zeros are not results.
    """
    if engine != PFLOTRAN:
        return set()
    primary_free_ion_concentration = raw.get("primary_free_ion_concentration") or []
    primary_activity_coeff = raw.get("primary_activity_coeff") or []
    return {
        index
        for index, (free_ion, activity_coeff) in enumerate(
            zip(primary_free_ion_concentration, primary_activity_coeff)
        )
        if free_ion == 0 and activity_coeff == 0
    }
