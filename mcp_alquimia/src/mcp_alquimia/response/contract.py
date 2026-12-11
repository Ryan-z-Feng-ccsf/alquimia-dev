"""Shape engine results into the compact, name-keyed JSON returned to MCP clients.

The engine process reports Alquimia's state as positional vectors with full
precision; those raw snapshots stay in the session artifacts. Clients receive
values keyed by species or mineral name, rounded, and with units sent once by
setup instead of in every response.

Auxiliary output follows one rule: a vector with no names is left out, a field
the engine does not provide is null with its reason in unavailable (never 0), and
a field the engine does provide is always sent, 0 included.
"""

import json
from typing import Any

from ..utils.numerics import PH_DECIMALS, round_significant
from ..utils.units import RESPONSE_UNITS
from .engine_output_support import (
    defined_zero_species_indices,
    normalize_auxiliary,
    ph_unavailable_reason,
    saturation_index_null_reason,
    unprovided_reason,
)
from .state_validity import state_warnings

# Staged setup keys the engine needs but the client does not.
_SETUP_INTERNALS = ("engine", "input_file", "condition_name")

# Response field, raw snapshot key, and the Alquimia engine functionality flags shown after
# it. A flag is shown only when false (the engine ignores that setting); true is noise.
# Pressure is not in the snapshot, so its flag follows temperature.
_PHYSICAL_FIELDS = (
    ("temperature", "temperature", ("temperature_dependent", "pressure_dependent")),
    ("porosity", "porosity", ("porosity_update",)),
)

# Response group, raw state vector, and the metadata list naming its entries.
_NAMED_GROUPS = (
    ("aqueous_total", "total_mobile", "primary_names"),
    ("immobile_total", "total_immobile", "primary_names"),
    ("mineral_volume_fraction", "mineral_volume_fraction", "mineral_names"),
)

# Auxiliary output sent with every state: response group, raw vector, metadata names.
_AUXILIARY_GROUPS = (
    ("mineral_saturation_index", "mineral_saturation_index", "mineral_names"),
    ("mineral_rate", "mineral_reaction_rate", "mineral_names"),
    ("gas_partial_pressure", "gas_partial_pressure", "gas_names"),
    ("aqueous_kinetic_rate", "aqueous_kinetic_rate", "aqueous_kinetic_names"),
)

# Speciation sent only by get_speciation: response group and raw vector.
_SPECIATION_GROUPS = (
    ("free_ion_concentration", "primary_free_ion_concentration"),
    ("activity_coefficient", "primary_activity_coeff"),
)


def _round_or_none(value: float | None) -> float | None:
    """round_significant, keeping None (a value the engine output cannot define)."""
    return None if value is None else round_significant(value)


def to_json(payload: dict[str, Any]) -> str:
    """Serialize a response without whitespace, rejecting non-finite numbers."""
    return json.dumps(payload, separators=(",", ":"), allow_nan=False)


def shape_metadata(
    raw: dict[str, Any],
    metadata: dict[str, Any],
    engine: str
) -> dict[str, Any]:
    """Key a raw engine snapshot by name and round it.

    Args:
        raw: Engine snapshot with total_mobile, total_immobile and
            mineral_volume_fraction vectors, pH (None for ONNX, -100 without H+),
            temperature, porosity and, except for ONNX, the auxiliary
            vectors of engine_output_support.AUXILIARY_VECTORS.
        metadata: Engine setup metadata; primary_names, mineral_names, gas_names
            and aqueous_kinetic_names give the order of the vectors, and functionality holds
            the engine's temperature_dependent, pressure_dependent and
            porosity_update flags.
        engine: Engine name as list_cases gives it.

    Returns:
        pH, temperature, porosity, the functionality flags that are false, the
        named groups of RESPONSE_UNITS, and unavailable: {field: reason} for each
        field sent as null. Groups without names are omitted.

    Raises:
        ValueError: A vector's length differs from its list of names.
    """
    state = {}
    unavailable = {}
    
    # When pH is -100, return `null` and add an `unavailable.pH` note.
    ph_reason = ph_unavailable_reason(engine, raw.get("pH"))
    state["pH"] = None if ph_reason else round(raw["pH"], PH_DECIMALS)
    if ph_reason:
        unavailable["pH"] = ph_reason
    functionality = metadata.get("functionality", {})
    for name, source, flags in _PHYSICAL_FIELDS:
        if source in raw:
            state[name] = round_significant(raw[source])
        for flag in flags:
            if functionality.get(flag) is False:
                state[flag] = False
    for name, source, metadata_name in _NAMED_GROUPS:
        values = raw.get(source) or []
        if values:
            state[name] = {
                key: round_significant(value)
                for key, value in zip(metadata[metadata_name], values, strict=True)
            }
    # When the engine doesn't provide a group, return `null` and add a note to a new state-level
    # `unavailable: {field: reason}` map, instead of returning zeros.
    auxiliary = normalize_auxiliary(raw, engine)
    for name, source, metadata_name in _AUXILIARY_GROUPS:
        names = metadata.get(metadata_name) or []
        if not names:
            continue
        # Engine Has a group, but never fills it
        reason = unprovided_reason(engine, source, raw)
        if reason:
            state[name] = None
            unavailable[name] = reason
            continue
        state[name] = {
            key: _round_or_none(value)
            for key, value in zip(names, auxiliary[source], strict=True)
        }
        # CrunchFlow: -500 (no saturation index)
        # PFloTran: Q/K == 0
        for key, value in state[name].items():
            if value is None:
                unavailable[f"{name}.{key}"] = saturation_index_null_reason(engine)
    if unavailable:
        state["unavailable"] = unavailable
    return state


def _with_warnings(
    response: dict[str, Any],
    warnings: list[str]
) -> dict[str, Any]:
    """Add warnings to a response only when there are any."""
    if warnings:
        response["warnings"] = warnings
    return response


def shape_setup(result: dict[str, Any]) -> dict[str, Any]:
    """The setup response: session identity, settings, time_config, units, initial state.

    Warnings about atypical settings or an unreliable initial state are included
    only when there are any.

    Args:
        result: SessionManager.setup's session_id, case, engine, staged setup,
            time_config, warnings, and the initialized raw state with its metadata.
    """
    response = {
        "session_id": result["session_id"],
        "case": result["case"],
        "engine": result["engine"],
        "settings": {
            key: value for key, value in result["setup"].items()
            if key not in _SETUP_INTERNALS  # Physical condition
        },
        "time_config": result["time_config"],
        "units": RESPONSE_UNITS,
        "state": shape_metadata(result["state"], result["metadata"], result["engine"]),
    }
    return _with_warnings(
        response,
        list(result.get("warnings") or [])
        + state_warnings(result["state"], result["metadata"], result["engine"]),
    )


def shape_react(result: dict[str, Any]) -> dict[str, Any]:
    """The react response: this call's steps and dt, cumulative time and steps, state.

    Warnings about an unreliable state are included only when there are any.

    Args:
        result: SessionManager.react's raw state, metadata, engine, dt and max_steps.
    """
    raw = result["state"]
    response = {
        "time": raw["time"],
        "total_steps": raw["total_steps"],
        "steps": result["max_steps"],
        "dt": result["dt"],
        "state": shape_metadata(raw, result["metadata"], result["engine"]),
    }
    return _with_warnings(response, state_warnings(raw, result["metadata"], result["engine"]))


def shape_speciation(result: dict[str, Any]) -> dict[str, Any]:
    """The get_speciation response: free-ion concentrations and activity coefficients.

    Keyed by primary species. Species whose values are 0 by definition (PFLOTRAN's
    immobile species) are left out; secondary species are not sent because
    Alquimia does not name them.

    Args:
        result: SessionManager.latest_state's raw state, metadata and engine.

    Returns:
        time, the two groups (null with unavailable reasons when the engine does
        not provide them), and unavailable when any group is null.
    """
    raw, metadata, engine = result["state"], result["metadata"], result["engine"]
    response: dict[str, Any] = {"time": raw["time"]}
    unavailable = {}
    auxiliary = normalize_auxiliary(raw, engine)
    skipped_indices = defined_zero_species_indices(raw, engine)
    for name, source in _SPECIATION_GROUPS:
        reason = unprovided_reason(engine, source, raw)
        if reason:
            response[name] = None
            unavailable[name] = reason
            continue
        response[name] = {
            key: round_significant(value)
            for index, (key, value) in enumerate(
                zip(metadata["primary_names"], auxiliary[source], strict=True)
            )
            if index not in skipped_indices
        }
    if unavailable:
        response["unavailable"] = unavailable
    return response
