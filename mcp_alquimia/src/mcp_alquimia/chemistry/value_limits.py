"""Allowed and typical ranges of the chemistry values a setup request may change.

A value outside its allowed range cannot be initialized by either engine (e.g.
pH 19 makes PFLOTRAN exit and CrunchFlow hang), so it is rejected before an
engine starts. A value outside its typical range runs, but lies beyond the
validity of the engines' activity models and is reported as a warning.

Values use the engine-independent units of utils.units.CHEMISTRY_UNITS.
"""

from dataclasses import dataclass
from typing import Any

# Upper pe of water stability at 25 degC: pe = 20.78 - pH (O2 at 1 bar); the
# lower bound is pe = -pH (H2 at 1 bar).
PE_OXIDIZING_LIMIT = 20.78


@dataclass(frozen=True)
class Limits:
    """Allowed and typical range of one kind of value; None leaves an end open.

    Attributes:
        minimum: Smallest allowed value.
        maximum: Largest allowed value.
        exclusive_minimum: True if the minimum itself is not allowed (e.g. a
            concentration must be positive).
        typical_minimum: Smaller values run with a warning.
        typical_maximum: Larger values run with a warning.
        reason: Why the allowed range exists, sent with a rejection.
        caution: Why the typical range exists, sent with a warning.
    """

    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: bool = False
    typical_minimum: float | None = None
    typical_maximum: float | None = None
    reason: str = ""
    caution: str = ""

    def allows(self, value: float) -> bool:
        """Check whether a value falls within the allowed bounds.

        Args:
            value: Numeric value to validate.

        Returns:
            True if value satisfies minimum (strictly when exclusive_minimum is
            True) and maximum constraints, False otherwise.
        """
        if self.minimum is not None:
            if value < self.minimum or (
                self.exclusive_minimum and value == self.minimum
            ):
                return False
        return self.maximum is None or value <= self.maximum

    def is_typical(self, value: float) -> bool:
        """Check whether a value falls within the typical (warning-free) range.

        Args:
            value: Numeric value to evaluate.

        Returns:
            True if value lies within [typical_minimum, typical_maximum] (ignoring
            unset bounds), False if it should trigger a caution warning.
        """
        return (self.typical_minimum is None or value >= self.typical_minimum) and (
            self.typical_maximum is None or value <= self.typical_maximum
        )

    def allowed_text(self) -> str:
        """Format the allowed range as a human-readable interval or inequality.

        Returns:
            Interval or inequality string such as "[0, 14]", "(0, 1]", or "> 0"
            for use in rejection error messages.
        """
        if self.maximum is None:
            return f"{'>' if self.exclusive_minimum else '>='} {self.minimum:g}"
        opening = "(" if self.exclusive_minimum else "["
        return f"{opening}{self.minimum:g}, {self.maximum:g}]"

    def typical_text(self) -> str:
        """Format the typical range as a human-readable interval or inequality.

        Returns:
            Interval or inequality string such as "[2, 12]", "<= 1", or ">= 0"
            for use in caution warning messages.
        """
        if self.typical_minimum is None:
            return f"<= {self.typical_maximum:g}"
        if self.typical_maximum is None:
            return f">= {self.typical_minimum:g}"
        return f"[{self.typical_minimum:g}, {self.typical_maximum:g}]"

    def describe(self) -> dict[str, float]:
        """Serialize configured bounds into a compact dictionary for JSON output.

        Maps minimum to "above" when exclusive_minimum is True, or "min"
        otherwise. Unset (None) bounds are omitted.

        Returns:
            Dictionary mapping active bound keys ("min", "above", "max",
            "typical_min", "typical_max") to their numeric values.
        """
        ends = {
            "above"
            if self.exclusive_minimum
            else "min": self.minimum,  # "above": minimum / "min": minimum
            "max": self.maximum,
            "typical_min": self.typical_minimum,
            "typical_max": self.typical_maximum,
        }
        return {key: value for key, value in ends.items() if value is not None}


_CONCENTRATION = Limits(
    minimum=0.0,
    exclusive_minimum=True,
    typical_maximum=1.0,
    reason="a concentration must be positive.",
    caution="above 1 mol/L the engines' dilute activity models are inaccurate.",
)

# Keyed by the constraint names of chemistry.model.Aqueous.
CONSTRAINT_LIMITS = {
    # Negative log10 of H+ activity; allowed [0, 14], typical [2, 12] for dilute activity models.
    "pH": Limits(
        minimum=0.0,
        maximum=14.0,
        typical_minimum=2.0,
        typical_maximum=12.0,
        reason="outside it the H+ or OH- activity exceeds 1, which the engines cannot "
        "initialize.",
        caution="outside pH 2-12 the ionic strength is high enough that the activity "
        "models are inaccurate.",
    ),
    # Negative log10 of electron activity; allowed [-20, 25], typical [-pH, 20.78 - pH] at 25 degC.
    "pe": Limits(
        minimum=-20.0,
        maximum=25.0,
        reason="it lies far outside the redox stability of water.",
        caution="it lies outside the stability of water at this pH "
        f"(-pH to {PE_OXIDIZING_LIMIT} - pH at 25 degC).",
    ),
    # Total component concentration (mol/L water); allowed > 0, typical <= 1 (H+ is signed, |total| <= 1).
    "total": _CONCENTRATION,
    # Free primary species concentration (mol/L water); allowed > 0, typical <= 1.
    "free": _CONCENTRATION,
    # Linear concentration (mol/L water), stored as log10 in PFLOTRAN; allowed > 0, typical <= 1.
    "log": _CONCENTRATION,
    # Dimensionless species activity; allowed > 0, typical <= 1 for dilute solutions.
    "activity": Limits(
        minimum=0.0,
        exclusive_minimum=True,
        typical_maximum=1.0,
        reason="an activity must be positive.",
        caution="an activity above 1 is far beyond dilute solution.",
    ),
    # Gas partial pressure (bar); allowed > 0, typical <= 100 for ideal-gas databases.
    "gas": Limits(
        minimum=0.0,
        exclusive_minimum=True,
        typical_maximum=100.0,
        reason="a partial pressure must be positive.",
        caution="above 100 bar the ideal-gas fugacity of the databases is inaccurate.",
    ),
}

# Mineral kinetic rate constants in mol/m^2/s; positivity is checked by the request.
# allowed > 0, typical <= 1000
RATE_LIMITS = Limits(
    minimum=0.0,
    exclusive_minimum=True,
    typical_maximum=1e-3,
    reason="a rate constant must be positive.",
    caution="it exceeds the fastest measured mineral rates (about 1e-4 mol/m^2/s) and "
    "may need a much smaller dt.",
)

# Mineral volume fraction in m^3 mineral/m^3 bulk; allowed (0, 1], typical [0.001, 0.5].
VOLUME_FRACTION_LIMITS = Limits(
    minimum=0.0,
    maximum=1.0,
    exclusive_minimum=True,
    typical_minimum=1e-3,
    typical_maximum=0.5,
    reason="a kinetic mineral needs a positive volume fraction no larger than the bulk "
    "volume.",
    caution="outside 0.001-0.5 the mineral either vanishes within a few steps or leaves "
    "little pore space.",
)

# Bulk reactive surface area in m^2 mineral/m^3 bulk; allowed > 0, typical [1, 1e5].
SURFACE_AREA_LIMITS = Limits(
    minimum=0.0,
    exclusive_minimum=True,
    typical_minimum=1.0,
    typical_maximum=1e5,
    reason="a kinetic mineral reacts only through a positive surface area.",
    caution="outside 1-1e5 m^2/m^3 the rate is far from that of natural sediments and "
    "may need a different dt.",
)

# The H+ component's total may be negative: hydroxide counts as -1 H+.
_SIGNED_TOTALS = {"H+"}


def _rejection(label: str, value: float, limits: Limits) -> ValueError:
    """Build a ValueError explaining why a value was rejected and its allowed range.

    Formats an actionable message for the agent that includes the allowed
    interval, the physical or numerical reason for the bound, and an instruction
    not to retry the same value.

    Args:
        label: Human-readable identifier for the validated field or constraint
            (e.g. "H+ (pH constraint)").
        value: The out-of-range numeric value that was rejected.
        limits: Range definition providing the allowed interval text and
            rejection reason.

    Returns:
        A ValueError instance ready to be raised by the caller.
    """
    return ValueError(
        f"{label} {value:g} is outside the allowed range {limits.allowed_text()}: "
        f"{limits.reason} Choose a value in range; retrying this one fails the same way."
    )


def check_aqueous(
    name: str, constraint: str, value: float, ph: float | None = None
) -> str | None:
    """Check a new aqueous constraint value against its limits.

    Args:
        name: Primary species, e.g. H+.
        constraint: Its constraint type (chemistry.model.Aqueous.constraint).
        value: New value in the constraint's engine-independent unit.
        ph: The condition's pH after the request, if H+ is fixed by pH; it
            places the typical pe window.

    Returns:
        A warning if the value is allowed but atypical, otherwise None.

    Raises:
        ValueError: The value is outside the allowed range.
    """
    limits = CONSTRAINT_LIMITS.get(constraint)
    if limits is None:
        return None
    label = f"{name} ({constraint} constraint)"

    # For the H+ total
    # the value can be negative
    if constraint == "total" and name in _SIGNED_TOTALS:
        # Only the typical magnitude applies to a signed total
        if abs(value) > limits.typical_maximum:
            return f"{label} {value:g}: |total| > {limits.typical_maximum:g}; {limits.caution}"
        return None
    if not limits.allows(value):
        raise _rejection(label, value, limits)
    if constraint == "pe":
        if ph is not None and not -ph <= value <= PE_OXIDIZING_LIMIT - ph:
            return (
                f"{label} {value:g} is outside [{-ph:g}, {PE_OXIDIZING_LIMIT - ph:g}] "
                f"at pH {ph:g}: {limits.caution}"
            )
        return None
    if not limits.is_typical(value):
        return f"{label} {value:g} is outside the typical range {limits.typical_text()}: {limits.caution}"
    return None


def check_rate(name: str, value: float) -> str | None:
    """Warn about a rate constant (mol/m^2/s) above RATE_LIMITS' typical maximum.

    Raises:
        ValueError: The rate is not positive.
    """
    label = f"{name} rate constant"
    if not RATE_LIMITS.allows(value):
        raise _rejection(label, value, RATE_LIMITS)
    if not RATE_LIMITS.is_typical(value):
        return f"{label} {value:g} mol/m^2/s: {RATE_LIMITS.caution}"
    return None


def check_solid_volume(mineral_volume: float, porosity: float) -> None:
    """Reject mineral volume fractions that leave no room for the pore space.

    Args:
        mineral_volume: Sum of the condition's mineral volume fractions after
            the request, m^3 mineral/m^3 bulk.
        porosity: Porosity of the run, m^3 pore/m^3 bulk.

    Raises:
        ValueError: Minerals plus porosity exceed the bulk volume.
    """
    if mineral_volume + porosity > 1.0:
        raise ValueError(
            f"Mineral volume fractions sum to {mineral_volume:g} and porosity is "
            f"{porosity:g}; together they exceed the bulk volume (1). Lower a mineral "
            "volume_fraction or the porosity."
        )


def describe_limits() -> dict[str, Any]:
    """The limits get_chemistry reports, keyed by constraint type plus mineral fields.

    Values outside min/max (or not above `above`) are rejected; values outside
    typical_min/typical_max run with a warning.
    """
    return {
        **{name: limits.describe() for name, limits in CONSTRAINT_LIMITS.items()},
        "rates": RATE_LIMITS.describe(),
        "volume_fraction": VOLUME_FRACTION_LIMITS.describe(),
        "surface_area": SURFACE_AREA_LIMITS.describe(),
        "notes": [
            "H+ with a total constraint may be negative (hydroxide counts as -1 H+).",
            f"pe is typical within [-pH, {PE_OXIDIZING_LIMIT} - pH].",
            "Mineral volume fractions plus porosity must not exceed 1.",
        ],
    }
