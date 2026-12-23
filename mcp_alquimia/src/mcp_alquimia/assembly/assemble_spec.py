"""Request and validated specification of an assembled chemical system.

A SystemRequest names primaries (with their constraints), kinetic minerals and
gases. build_spec traces them through the database's reaction graph, applies
the temperature and redox rules, validates every value and returns a
SystemSpec that render_pflotran writes as a PFLOTRAN input.
"""

from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..chemistry.value_limits import (
    RATE_LIMITS,
    SURFACE_AREA_LIMITS,
    VOLUME_FRACTION_LIMITS,
    Limits,
    check_aqueous,
)
from ..requests.setup import BOILING_POINT, Finite, Name, Temperature
from ..utils.units import MINERAL_UNITS
from .pflotran_db import DATABASES, Database, load_database
from .reaction_graph import (
    ISOTHERMAL_TEMPERATURE,
    PROTON,
    REDOX_PRIMARY,
    WATER,
    Closure,
    ReactionGraph,
)


class ConstraintType(str, Enum):
    """Constraint type: T total, F free, P pH, Z charge balance, M mineral, G gas."""

    T = "T"  # total concentration, mol/L water
    F = "F"  # free ion concentration, mol/L water
    P = "P"  # pH
    Z = "Z"  # charge balance
    M = "M"  # equilibrium with a mineral
    G = "G"  # equilibrium with a gas


# Keys of chemistry.value_limits.CONSTRAINT_LIMITS for each constraint type; M and Z
# values are initial guesses and are not range-checked.
_LIMIT_KEYS = {
    ConstraintType.T: "total",
    ConstraintType.F: "free",
    ConstraintType.P: "pH",
    ConstraintType.G: "gas",
}
_PARTNER_TYPES = {ConstraintType.M: "minerals", ConstraintType.G: "gases"}

# Limits, unit and calcite-short example of each kinetic mineral field, for range hints.
_MINERAL_FIELDS = {
    "rate_constant": (RATE_LIMITS, MINERAL_UNITS["rates"], "1e-9"),
    "volume_fraction": (
        VOLUME_FRACTION_LIMITS,
        MINERAL_UNITS["volume_fraction"],
        "0.2",
    ),
    "surface_area": (SURFACE_AREA_LIMITS, "m^2/m^3", "100"),
}


class PrimaryConstraint(BaseModel):
    """How one primary species is fixed in the initial condition.

    Attributes:
        type: Constraint letter.
        value: mol/L water for T and F, pH for P, bar for G; an initial guess of
            the concentration for M and Z.
        partner: Mineral (M) or gas (G) the species is in equilibrium with.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    type: ConstraintType = Field(strict=False)
    value: Finite = Field(
        description="mol/L water for T and F, pH for P, bar for G; a starting "
        "concentration guess for M and Z."
    )
    partner: Name | None = Field(
        default=None,
        description="Mineral (M) or gas (G), also listed in minerals or gases.",
    )


class MineralInput(BaseModel):
    """Kinetic mineral inputs; all three are required, None marks a missing one.

    Attributes:
        rate_constant: mol/m^2/s.
        volume_fraction: m^3 mineral/m^3 bulk.
        surface_area: m^2 mineral/m^3 bulk.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    rate_constant: Finite | None = Field(
        default=None, description="mol/m^2/s, not log10."
    )
    volume_fraction: Finite | None = Field(
        default=None, description="m^3 mineral/m^3 bulk."
    )
    surface_area: Finite | None = Field(
        default=None, description="m^2 mineral/m^3 bulk."
    )


class SystemRequest(BaseModel):
    """A chemical system to assemble from a PFLOTRAN database.

    Attributes:
        database: Name of a packaged database (DATABASES); never a path, so a
            client cannot make the server read another file.
        primaries: Primary species to their constraints, H+ included.
        minerals: Kinetic minerals to their inputs.
        gases: Gases to include as passive gas species.
        redox: Add O2(aq) and form redox partners (e.g. Fe+++ from Fe++).
        temperature: degC; anything but 25 runs nonisothermal.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    database: Literal[tuple(DATABASES)] = "hanford"
    primaries: dict[Name, PrimaryConstraint] = Field(
        description="Primary species to its constraint; H+ is required, H2O is implicit."
    )
    minerals: dict[Name, MineralInput] = Field(
        default_factory=dict,
        description="Kinetic mineral to its three required inputs.",
    )
    gases: list[Name] = Field(default_factory=list, description="Gases to include.")
    redox: bool = Field(
        default=False,
        description="Add O2(aq) (then list it in primaries) and form redox partners, "
        "e.g. Fe+++ from Fe++.",
    )
    temperature: Temperature = Field(
        default=25.0,
        description="degC, 0-300; setup runs at it. Not 25 drops species lacking data.",
    )


class SystemSpec(BaseModel):
    """A validated chemical system, ready to render.

    Attributes:
        database: Absolute database path.
        temperature: degC.
        isothermal: True at 25 degC, where log K is needed only at 25 degC.
        redox: Whether O2(aq) is in the basis.
        primaries: Basis without H2O, in database order.
        secondaries: Every aqueous complex the basis forms, in database order.
        gases: Requested gases plus the gases a listed reaction goes through
            (e.g. O2(g) for Fe+++), in database order.
        minerals: Requested minerals, in database order, with every field set.
        constraints: One constraint per primary.
        dropped: (species, reason) removed by the temperature rule.
        warnings: Values that are allowed but outside their typical range.
    """

    database: Path
    temperature: float
    isothermal: bool
    redox: bool
    primaries: list[str]
    secondaries: list[str]
    gases: list[str]
    minerals: dict[str, MineralInput]
    constraints: dict[str, PrimaryConstraint]
    dropped: list[tuple[str, str]]
    warnings: list[str]


def _hint(limits: Limits, unit: str, example: str) -> str:
    """Allowed and typical range of a mineral field, with the calcite-short value."""
    return (
        f"Allowed {limits.allowed_text()} {unit}, typical {limits.typical_text()}; "
        f"e.g. calcite-short uses {example}."
    )


def _check_mineral(
    name: str, mineral: MineralInput, errors: list[str], warnings: list[str]
):
    """Check one mineral's three inputs, appending errors and warnings."""
    for field_name, (limits, unit, example) in _MINERAL_FIELDS.items():
        value = getattr(mineral, field_name)
        path = f"minerals.{name}.{field_name}"
        if value is None:
            errors.append(f"{path}: missing. {_hint(limits, unit, example)}")
        elif not limits.allows(value):
            errors.append(
                f"{path}: {value:g} is invalid. {_hint(limits, unit, example)}"
            )
        elif not limits.is_typical(value):
            warnings.append(
                f"{name} {field_name} {value:g} {unit} is outside the typical "
                f"range {limits.typical_text()}: {limits.caution}"
            )


def _unavailable_reason(
    graph: ReactionGraph,
    name: str,
    basis: set[str],
    redox: bool,
    dropped: dict[str, str],
) -> str:
    """Why a requested mineral or gas is not in the filtered closure."""
    if name in dropped:
        return dropped[name]
    # Only reached when O2(aq) is not listed; a listed O2(aq) with redox off is
    # rejected by rule 1 instead
    if not redox and REDOX_PRIMARY in graph.primaries_for(name, basis, redox):
        return f"needs {REDOX_PRIMARY}; set redox=true"
    return "cannot be formed from the primaries"


def _gases_with_intermediates(
    graph: ReactionGraph, formed_gases: list[str], listed: list[str]
) -> set[str]:
    """The requested gases plus every formed gas a listed reaction goes through.

    PFLOTRAN stops with "Species O2(g) listed in reaction for ClO- not found among
    primary, secondary, or gas species" unless such an intermediate is listed,
    so it is written as a passive gas.

    Args:
        graph: Graph of the database.
        formed_gases: Gases in the filtered closure.
        listed: Secondaries, minerals and requested gases written to the input.
    """
    # Seed with gases explicitly requested and available in the closure.
    gases = {name for name in listed if name in formed_gases}
    pending = list(listed)
    while pending:
        for reactant in graph.ingredients[pending.pop()]:
            if reactant in formed_gases and reactant not in gases:
                gases.add(reactant)
                # Queue the gas itself in case its reaction depends on another gas
                pending.append(reactant)
    return gases


def check_primary_names(
    db: Database, names: list[str], redox: bool, errors: list[str]
) -> None:
    """Rule 1 for primaries: each is a database primary, not H2O, not ignored.

    Shared with search_database, so both tools reject a name the same way.

    Args:
        db: The database.
        names: Requested primary names.
        redox: The request's redox switch.
        errors: Receives one "primaries.<name>: ..." message per bad name.
    """
    for name in names:
        path = f"primaries.{name}"
        if name in db.ignored:
            errors.append(f"{path}: not used by assembly: {db.ignored[name]}.")
        elif name == WATER:
            errors.append(f"{path}: {WATER} is always present; remove it.")
        elif name not in db.primaries:
            actual_kind = db.reactions[name].kind if name in db.reactions else None
            errors.append(
                f"{path}: not a primary species of {db.path.name}"
                + (
                    f"; it is a {actual_kind}, formed automatically."
                    if actual_kind
                    else "."
                )
            )
        elif name == REDOX_PRIMARY and not redox:
            # A listed O2(aq) joins the basis, so without this check redox phases
            # would form while redox is off; rule 2 then reports nothing
            errors.append(
                f"{path}: {REDOX_PRIMARY} is the redox primary; set redox=true."
            )


def _check_names(db: Database, request: SystemRequest, errors: list[str]) -> None:
    """Rule 1: every name exists in the database with its role and is not ignored."""
    check_primary_names(db, list(request.primaries), request.redox, errors)
    for field_name, expected_kind, names in (
        ("minerals", "mineral", request.minerals),
        ("gases", "gas", request.gases),
    ):
        for name in names:
            path = f"{field_name}.{name}"
            if name in db.ignored:
                errors.append(f"{path}: not used by assembly: {db.ignored[name]}.")
            elif name not in db.reactions or db.reactions[name].kind != expected_kind:
                errors.append(f"{path}: not a {expected_kind} of {db.path.name}.")


def _phase_paths(request: SystemRequest) -> list[tuple[str, str]]:
    """(field path, name) of each requested mineral and gas."""
    return [
        *((f"minerals.{name}", name) for name in request.minerals),
        *((f"gases.{name}", name) for name in request.gases),
    ]


def _basis(
    graph: ReactionGraph, request: SystemRequest, errors: list[str]
) -> tuple[set[str], set[str]]:
    """The requested basis, and that basis plus the primaries the phases trace back to.

    Each traced primary the request does not list is reported (rule 2): the phase
    cannot form without it, so the client must add it with a constraint.

    Returns:
        (requested basis, full basis); both include H2O, H+ and, with redox on, O2(aq).
    """
    db = graph.db
    requested_basis = {WATER, PROTON} | {
        name for name in request.primaries if name in db.primaries
    }
    if request.redox:
        requested_basis.add(REDOX_PRIMARY)
    basis = set(requested_basis)
    for path, name in _phase_paths(request):
        if name not in db.reactions or name in db.ignored:
            continue
        traced = graph.primaries_for(name, requested_basis, request.redox)
        for needed_primary in sorted(traced - requested_basis):
            if needed_primary == REDOX_PRIMARY:
                continue  # _check_available reports it as needing redox instead
            basis.add(needed_primary)
            errors.append(
                f"{path}: needs {needed_primary}; add primaries.{needed_primary} "
                "with a constraint."
            )
    return requested_basis, basis


def _check_available(
    graph: ReactionGraph,
    request: SystemRequest,
    available: Closure,
    requested_basis: set[str],
    errors: list[str],
) -> None:
    """Rule 2: requested minerals and gases form and pass the temperature rule.

    Missing traced primaries are reported earlier by _basis; this covers the rest:
    redox off, a dropped ingredient, or no log K at the temperature.
    """
    dropped = dict(available.dropped)
    formed = {*available.minerals, *available.gases}
    for path, name in _phase_paths(request):
        if name in graph.db.reactions and name not in formed:
            reason = _unavailable_reason(
                graph, name, requested_basis, request.redox, dropped
            )
            errors.append(f"{path}: not available: {reason}.")


def _check_constraints(request: SystemRequest, errors: list[str]) -> None:
    """Rules 3-5: required constraints, at most one Z, and M/G partners."""
    if PROTON not in request.primaries:
        errors.append(
            f"primaries.{PROTON}: missing; it needs a constraint, e.g. P (pH) or T (total)."
        )
    if request.redox and REDOX_PRIMARY not in request.primaries:
        errors.append(
            f"primaries.{REDOX_PRIMARY}: missing; it needs a constraint, e.g. T or "
            "G O2(g), because redox is on."
        )
    charge = [
        name for name, c in request.primaries.items() if c.type == ConstraintType.Z
    ]
    if len(charge) > 1:
        errors.append(
            f"primaries: at most one Z (charge balance) constraint; got {', '.join(charge)}."
        )
    for name, constraint in request.primaries.items():
        letter = constraint.type.value
        path = f"primaries.{name}.partner"
        partner_field = _PARTNER_TYPES.get(constraint.type)
        if partner_field is None:
            if constraint.partner is not None:
                errors.append(f"{path}: a {letter} constraint takes no partner.")
            continue
        partners = request.minerals if partner_field == "minerals" else request.gases
        if constraint.partner is None:
            errors.append(
                f"{path}: missing; a {letter} constraint needs a partner from {partner_field}."
            )
        elif constraint.partner not in partners:
            errors.append(
                f"{path}: {constraint.partner} must also be in {partner_field}."
            )


def _check_minerals(
    request: SystemRequest, errors: list[str], warnings: list[str]
) -> None:
    """Rule 6: kinetic mineral inputs.

    Their total volume against the porosity is setup's check, because setup owns
    the porosity (DESIGN.md §5, one owner per variable).
    """
    for name, mineral in request.minerals.items():
        _check_mineral(name, mineral, errors, warnings)


def _check_values(
    request: SystemRequest, errors: list[str], warnings: list[str]
) -> None:
    """Rule 7: concentrations and pH use setup's CONSTRAINT_LIMITS."""
    proton = request.primaries.get(PROTON)
    ph = proton.value if proton and proton.type == ConstraintType.P else None
    for name, constraint in request.primaries.items():
        if constraint.type not in _LIMIT_KEYS:
            continue
        try:
            limit_key = _LIMIT_KEYS[constraint.type]
            if warning := check_aqueous(name, limit_key, constraint.value, ph):
                warnings.append(warning)
        except ValueError as error:
            errors.append(f"primaries.{name}.value: {error}")


def build_spec(request: SystemRequest, database_path: Path | None = None) -> SystemSpec:
    """Assemble and validate the chemical system a request describes.

    Every error is collected before one ValueError is raised, so a client can
    fix them all at once.

    Args:
        request: The validated request.
        database_path: Any PFLOTRAN-format database, in place of the named
            request.database; for Python callers, never exposed to clients.

    Returns:
        The specification, with warnings for atypical values.

    Raises:
        ValueError: The request names unknown species, cannot form a requested
            mineral or gas, misses a constraint or mineral input, or has a value
            outside its allowed range.
        OSError: The database cannot be read.
    """
    db = load_database(database_path or DATABASES[request.database])
    graph = ReactionGraph(db)
    errors: list[str] = []
    warnings: list[str] = []
    if request.temperature > BOILING_POINT:
        warnings.append(
            f"temperature {request.temperature:g} degC is above {BOILING_POINT:g} degC; the "
            "engines treat water as liquid and do not check boiling."
        )

    _check_names(db, request, errors)
    requested_basis, basis = _basis(graph, request, errors)
    available = graph.available(basis, request.redox, request.temperature)
    _check_available(graph, request, available, requested_basis, errors)
    _check_constraints(request, errors)
    _check_minerals(request, errors, warnings)
    _check_values(request, errors, warnings)
    if errors:
        raise ValueError("Cannot assemble the system:\n- " + "\n- ".join(errors))

    gases = _gases_with_intermediates(
        graph,
        available.gases,
        [*available.secondaries, *request.minerals, *request.gases],
    )
    # Species written to the input file (excluding primaries); used below to
    # filter dropped entries so unrequested minerals/gases don't add noise.
    shown = {*available.secondaries, *request.minerals, *gases}
    return SystemSpec(
        database=db.path,
        temperature=request.temperature,
        isothermal=request.temperature == ISOTHERMAL_TEMPERATURE,
        redox=request.redox,
        primaries=[name for name in db.primaries if name in basis and name != WATER],
        secondaries=available.secondaries,
        gases=[name for name in db.reactions if name in gases],
        minerals={
            name: request.minerals[name]
            for name in db.reactions
            if name in request.minerals
        },
        constraints=dict(request.primaries),
        # Report dropped entries only if they are part of this system (shown) or
        # are automatic secondaries
        dropped=[
            (name, reason)
            for name, reason in available.dropped
            if name in shown or db.reactions[name].kind == "secondary"
        ],
        warnings=warnings,
    )
