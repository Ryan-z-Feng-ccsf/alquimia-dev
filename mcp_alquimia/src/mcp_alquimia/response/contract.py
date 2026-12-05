"""Shape engine results into the compact, name-keyed JSON returned to MCP clients.

The engine process reports Alquimia's state as positional vectors with full
precision; those raw snapshots stay in the session artifacts. Clients receive
values keyed by species or mineral name, rounded, and with units sent once by
setup instead of in every response.
"""

import json
from typing import Any

from ..utils.numerics import PH_DECIMALS, round_significant
from ..utils.units import RESPONSE_UNITS

# Staged setup keys the engine needs but the client does not.
_SETUP_INTERNALS = ("engine", "input_file", "initial_condition")

# Response field, raw snapshot key, and the Alquimia engine functionality flags shown after
# it. A flag is shown only when false (the engine ignores that setting); true is noise.
# Pressure is not in the snapshot, so its flag follows temperature.
_PHYSICAL_FIELDS = (
    ("temperature", "temperature_celsius", ("temperature_dependent", "pressure_dependent")),
    ("porosity", "porosity", ("porosity_update",)),
)

# Response group, raw state vector, and the metadata list naming its entries.
_NAMED_GROUPS = (
    ("aqueous_total", "total_mobile", "primary_species"),
    ("immobile_total", "total_immobile", "primary_species"),
    ("mineral_volume_fraction", "mineral_volume_fraction", "minerals"),
)


def to_json(payload: dict[str, Any]) -> str:
    """Serialize a response without whitespace, rejecting non-finite numbers."""
    return json.dumps(payload, separators=(",", ":"), allow_nan=False)


def shape_metadata(raw: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Key a raw engine snapshot by name and round it.

    Args:
        raw: Engine snapshot with total_mobile, total_immobile and
            mineral_volume_fraction vectors, pH (None for ONNX),
            temperature_celsius and porosity.
        metadata: Engine setup metadata; primary_species and minerals give the
            order of the vectors, and functionality holds the engine's
            temperature_dependent, pressure_dependent and porosity_update flags.

    Returns:
        pH, temperature, porosity, the functionality flags that are false, and the
        named groups of RESPONSE_UNITS. A null pH and empty groups are omitted.

    Raises:
        ValueError: A vector's length differs from its list of names.
    """
    state = {}
    if raw.get("pH") is not None:
        state["pH"] = round(raw["pH"], PH_DECIMALS)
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
    return state


def shape_setup(result: dict[str, Any]) -> dict[str, Any]:
    """The setup response: session identity, settings, time_config, units, initial state.

    Warnings about atypical settings are included only when there are any.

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
        "state": shape_metadata(result["state"], result["metadata"]),
    }
    if result.get("warnings"):
        response["warnings"] = result["warnings"]
    return response


def shape_react(result: dict[str, Any]) -> dict[str, Any]:
    """The react response: this call's steps and dt, cumulative time and steps, state.

    Args:
        result: SessionManager.react's raw state, metadata, dt and max_steps.
    """
    raw = result["state"]
    return {
        "time": raw["time"],
        "total_steps": raw["total_steps"],
        "steps": result["max_steps"],
        "dt": result["dt"],
        "state": shape_metadata(raw, result["metadata"]),
    }
