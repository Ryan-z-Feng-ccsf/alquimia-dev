"""Warnings for engine output that is physically impossible or known to be frozen.

A small model will not notice that a 0, a negative or a constant value is
suspicious, so the server says so explicitly. Checks run on values already
converted by normalize_auxiliary, never on raw engine scales (CrunchFlow's
ln(gamma) of 0 is a gamma of 1, not an error).
"""

from typing import Any

from .engine_output_support import (
    PFLOTRAN,
    defined_zero_species_indices,
    normalize_auxiliary,
)

# PFLOTRAN's RStep (reaction.F90) raises every aqueous total at or below this,
# negative ones included, to it for the solve and restores the initial value after
# every step, so such a total never changes (see the Alquimia known issues).
PFLOTRAN_TOTAL_FLOOR = 1e-40

# Components that databases use with negative coefficients (OH- = H2O - H+, reduced
# species written with negative O2(aq) or e-), so their totals can be negative in
# valid chemistry. Any other negative total is impossible. A database with an
# unusual basis may need another name here.
SIGNED_TOTAL_COMPONENTS = frozenset({"H+", "OH-", "e-", "O2(aq)", "H2(aq)"})

# Response group, raw vector and metadata names of values that cannot be negative.
_NONNEGATIVE_GROUPS = (
    ("immobile_total", "total_immobile", "primary_names"),
    ("mineral_volume_fraction", "mineral_volume_fraction", "mineral_names"),
    ("gas_partial_pressure", "gas_partial_pressure", "gas_names"),
)


def _negative_warning(field: str, value: float) -> str:
    """The warning for a value that cannot be negative."""
    return (
        f"{field} is {value:.6g}, which cannot be negative: this state is not reliable."
    )


def state_warnings(
    raw: dict[str, Any], metadata: dict[str, Any], engine: str
) -> list[str]:
    """Check one engine snapshot for values that cannot be trusted.

    Mineral rates and saturation indices are signed by definition and never
    flagged for their sign.

    Args:
        raw: Engine snapshot (positional vectors in the engine's own scales).
        metadata: Setup metadata; primary_names, mineral_names and gas_names name the
            vectors.
        engine: Engine name as list_cases gives it.

    Returns:
        One sentence per problem found, naming the field as the response does;
        empty when the state looks consistent.
    """
    warnings = []
    primary_names = metadata.get("primary_names", [])
    mineral_names = metadata.get("mineral_names", [])
    total_mobile = raw.get("total_mobile") or []
    auxiliary = normalize_auxiliary(raw, engine)

    # The sign is not the problem here (a negative H+ total is valid); the freeze is.
    if engine == PFLOTRAN:
        for name, total in zip(primary_names, total_mobile):
            if total <= PFLOTRAN_TOTAL_FLOOR:
                warnings.append(
                    f"PFLOTRAN does not update aqueous_total.{name} ({total:.6g}): it "
                    f"restores totals at or below {PFLOTRAN_TOTAL_FLOOR:g} to their initial "
                    "value after every step. The value itself can be valid chemistry, but "
                    f"it is frozen, so results that depend on {name} are unreliable on "
                    "PFLOTRAN; compare with CrunchFlow (Alquimia known issues)."
                )

    for name, total in zip(primary_names, total_mobile):
        if total < 0 and name not in SIGNED_TOTAL_COMPONENTS:
            warnings.append(_negative_warning(f"aqueous_total.{name}", total))

    for field, source, metadata_name in _NONNEGATIVE_GROUPS:
        for name, value in zip(metadata.get(metadata_name, []), raw.get(source) or []):
            if value < 0:
                warnings.append(_negative_warning(f"{field}.{name}", value))

    # Free ions and activity coefficients, except PFLOTRAN's immobile species, which
    # are 0 by definition. A free ion of 0 is impossible only when the total is positive.
    skipped_indices = defined_zero_species_indices(raw, engine)
    primary_free_ion_concentration = (
        auxiliary.get("primary_free_ion_concentration") or []
    )
    primary_activity_coeff = auxiliary.get("primary_activity_coeff") or []
    for index, name in enumerate(primary_names):
        if index in skipped_indices:
            continue
        total = total_mobile[index] if index < len(total_mobile) else 0.0
        if index < len(primary_activity_coeff) and primary_activity_coeff[index] <= 0:
            warnings.append(
                f"The engine reports activity coefficient {primary_activity_coeff[index]:.6g} "
                f"for {name}, which must be positive: this state is not reliable."
            )
        if index >= len(primary_free_ion_concentration):
            continue
        free_ion = primary_free_ion_concentration[index]
        if free_ion < 0:
            warnings.append(
                _negative_warning(f"free_ion_concentration.{name}", free_ion)
            )
        elif free_ion == 0 and total > 0:
            warnings.append(
                f"The engine reports free {name} 0 while its aqueous_total is "
                f"{total:.6g}: this state is not reliable."
            )

    # A dissolution rate for a mineral that is absent and undersaturated
    mineral_volume_fraction = raw.get("mineral_volume_fraction") or []
    mineral_saturation_index = auxiliary.get("mineral_saturation_index") or []
    mineral_reaction_rate = auxiliary.get("mineral_reaction_rate") or []
    for name, volume_fraction, saturation_index, reaction_rate in zip(
        mineral_names,
        mineral_volume_fraction,
        mineral_saturation_index,
        mineral_reaction_rate,
    ):
        if (
            volume_fraction <= 0
            and saturation_index is not None
            and saturation_index < 0
            and reaction_rate < 0
        ):
            warnings.append(
                f"mineral_rate.{name} is {reaction_rate:.6g} (dissolving) but no {name} is "
                "present and the water is undersaturated: this rate is not reliable."
            )
    return warnings
