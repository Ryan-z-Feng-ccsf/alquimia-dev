"""Parse a PFLOTRAN thermodynamic database (e.g. hanford.dat) into plain records.

The file has a temperature header and five sections, each closed by a 'null'
line: primary species, secondary (aqueous complex) reactions, gases, minerals
and surface complexes. Names are single-quoted.
"""

from dataclasses import dataclass, field
import functools
from pathlib import Path
import shlex
from typing import Literal

from ..utils.numerics import parse_number

# Packaged copy of the PFLOTRAN database repository's hanford.dat (DESIGN.md §5).
DEFAULT_DATABASE = Path(__file__).resolve().parent / "data" / "hanford.dat"
# Packaged databases a client may name; clients never pass a path.
DATABASES = {"hanford": DEFAULT_DATABASE}

# log K value PFLOTRAN reads as "no data" (DatabaseCheckLegitimateLogKs).
MISSING_LOG_K = 500.0

# All four reaction-based sections share the Reaction dataclass and parser,
# though "surface" complexes are stored separately in Database.surface_complexes
# because their names can repeat across different surface sites.
ReactionKind = Literal["secondary", "gas", "mineral", "surface"]
_REACTION_SECTIONS: tuple[ReactionKind, ...] = (
    "secondary",
    "gas",
    "mineral",
    "surface",
)


def _real(token: str) -> float:
    """Read a Fortran-style real such as 500.d0.

    Raises:
        ValueError: The token is not a finite number.
    """
    value = parse_number(token)
    if value is None:
        raise ValueError(f"expected a number, got {token!r}")
    return value


@dataclass(frozen=True)
class Primary:
    """A database primary species.

    Attributes:
        name: Species name, e.g. Ca++.
        a0: Debye-Huckel ion size parameter, Angstrom.
        charge: Ionic charge.
        molar_weight: g/mol.
    """

    name: str
    a0: float
    charge: float
    molar_weight: float


@dataclass(frozen=True)
class Reaction:
    """The reaction forming one secondary species, gas, mineral or surface complex.

    Attributes:
        species: Product species name.
        kind: Section the reaction was read from.
        stoich: Reactant name to coefficient, as written in the file.
        log_k: One log K per database temperature point; 500 kept as read.
        charge: Ionic charge (secondary species and surface complexes).
        a0: Debye-Huckel ion size parameter in Angstrom (secondary species only).
        molar_volume: cm^3/mol (gases and minerals only).
        molar_weight: g/mol.
    """

    species: str
    kind: ReactionKind
    stoich: dict[str, float]
    log_k: tuple[float, ...]
    charge: float | None
    a0: float | None
    molar_volume: float | None
    molar_weight: float


@dataclass(frozen=True)
class Database:
    """A parsed PFLOTRAN database.

    A dual-role name such as Fe+++ appears in both primaries and reactions.

    Attributes:
        path: Absolute path of the database file.
        temperatures: Temperature points of the log K tables, degC.
        primaries: Primary species by name, in file order (H2O included).
        reactions: Secondary, gas and mineral reactions keyed by product name, in
            file order.
        surface_complexes: Surface complexation reactions in file order; a name
            may repeat with different sites. Unused until sorption is supported.
        ignored: Primaries and reactions left out of primaries and reactions,
            name to reason (see _ignore_reason).
    """

    path: Path
    temperatures: tuple[float, ...]
    primaries: dict[str, Primary]
    reactions: dict[str, Reaction]
    surface_complexes: tuple[Reaction, ...] = ()
    ignored: dict[str, str] = field(default_factory=dict)

    def of_kind(self, kind: ReactionKind) -> list[str]:
        """Names of the reactions from one section, in file order."""
        return [
            name for name, reaction in self.reactions.items() if reaction.kind == kind
        ]


def _parse_reaction(
    tokens: list[str], kind: ReactionKind, num_temperatures: int
) -> Reaction:
    """Parse one reaction line; trailing tokens such as a source reference are ignored.

    Raises:
        ValueError: The line is shorter than its declared format.
    """
    name, position = tokens[0], 1
    # Gases and minerals
    molar_volume = None
    # Gases and minerals carry their molar volume before the reactant count
    if kind in ("gas", "mineral"):
        molar_volume = _real(tokens[position])
        position += 1
    num_reactants = int(_real(tokens[position]))
    position += 1
    stoich = {}
    for _ in range(num_reactants):
        stoich[tokens[position + 1]] = _real(tokens[position])
        position += 2
    log_k = tuple(
        _real(token) for token in tokens[position : position + num_temperatures]
    )
    position += num_temperatures
    a0 = charge = None
    # A secondary species carries a0 and charge, a surface complex only its charge
    if kind == "secondary":
        a0, charge = _real(tokens[position]), _real(tokens[position + 1])
        position += 2
    elif kind == "surface":
        charge = _real(tokens[position])
        position += 1
    if len(log_k) != num_temperatures or position >= len(tokens):
        raise ValueError(f"Truncated {kind} reaction for {name!r}")
    return Reaction(
        species=name,
        kind=kind,
        stoich=stoich,
        log_k=log_k,
        charge=charge,
        a0=a0,
        molar_volume=molar_volume,
        molar_weight=_real(tokens[position]),
    )


def _ignore_reason(name: str, reaction: Reaction | None, names: set[str]) -> str | None:
    """Why a primary or reaction is left out of assembly, or None to keep it.

    A starred name (O2(aq)*, Halite*) is alternative data for a species that
    mostly also exists unstarred; listing both would count it twice. A reaction
    without reactants (Rock(s)) is a placeholder that every closure would reach.
    No reaction in hanford.dat uses either kind, so leaving them out changes no
    other species.

    Args:
        name: Primary or reaction product name.
        reaction: Its reaction, or None for a primary.
        names: Every primary and reaction name in the database.
    """
    if name.endswith("*"):
        unstarred = name.rstrip("*")
        if unstarred in names:
            return f"alternative database entry; use {unstarred}"
        return "alternative database entry"
    if reaction is not None and not reaction.stoich:
        return "placeholder with no reactants"
    return None


def parse_pflotran_database(path: str | Path) -> Database:
    """Parse a PFLOTRAN-format database file.

    Args:
        path: Database file, e.g. hanford.dat.

    Returns:
        The parsed database, with an absolute path. Starred and placeholder
        entries are moved to Database.ignored (see _ignore_reason).

    Raises:
        OSError: The file cannot be read.
        ValueError: The header or a line does not follow the PFLOTRAN format.
    """
    path = Path(path).resolve()
    temperatures: tuple[float, ...] | None = None
    primaries: dict[str, Primary] = {}
    reactions: dict[str, Reaction] = {}  # Exclude surface complexes
    surface_complexes: list[Reaction] = []
    section = 0  # 0: primary, then the indices of _REACTION_SECTIONS plus 1
    for line_number, raw in enumerate(path.read_text().splitlines(), start=1):
        tokens = shlex.split(raw)
        if not tokens:
            continue
        try:
            if temperatures is None:
                if tokens[0] != "temperature points":
                    raise ValueError("expected the 'temperature points' header")
                count = int(tokens[1])
                temperatures = tuple(
                    _real(token) for token in tokens[2 : 2 + count]
                )
            elif tokens[0] == "null":
                section += 1
            elif section == 0:
                primaries[tokens[0]] = Primary(
                    tokens[0], _real(tokens[1]), _real(tokens[2]), _real(tokens[3])
                )
            elif section <= len(_REACTION_SECTIONS):
                kind = _REACTION_SECTIONS[section - 1]
                reaction = _parse_reaction(tokens, kind, len(temperatures))
                # Surface complexes have repetitive names
                if kind == "surface":
                    surface_complexes.append(reaction)
                elif reaction.species in reactions:
                    raise ValueError(f"{reaction.species!r} is defined twice")
                else:
                    reactions[reaction.species] = reaction
        except (IndexError, ValueError) as error:
            raise ValueError(f"{path}:{line_number}: {error}") from None
    if temperatures is None:
        raise ValueError(f"{path}: empty database")
    names = {*primaries, *reactions}
    ignored = {}
    for records in (primaries, reactions):
        for name, record in list(records.items()):
            reason = _ignore_reason(name, record if records is reactions else None, names)
            if reason:
                ignored[name] = reason
                del records[name]
    return Database(
        path, temperatures, primaries, reactions, tuple(surface_complexes), ignored
    )


@functools.cache
def _packaged_database(path: Path) -> Database:
    """A packaged database, parsed once per process."""
    return parse_pflotran_database(path)


def load_database(path: str | Path = DEFAULT_DATABASE) -> Database:
    """Parse a database (default hanford.dat); packaged ones are parsed once per process."""
    path = Path(path).resolve()
    if path in DATABASES.values():
        return _packaged_database(path)
    return parse_pflotran_database(path)
