"""Reaction graph over a parsed database: AND-closure, back-tracing and availability.

Species and reactions form a graph whose reaction edges point to the reactants
and carry their coefficients. A reaction fires, and its product becomes
present, only when all of its reactants are present (AND rule). Plain
reachability would pull in the whole database through hubs such as H+, H2O
and O2(g).
"""

from collections import deque
from dataclasses import dataclass, field

from .pflotran_db import MISSING_LOG_K, Database, Reaction

WATER = "H2O"
PROTON = "H+"
# The basis species redox reactions trace back to (through the O2(g) gas)
REDOX_PRIMARY = "O2(aq)"
# Temperature of the isothermal case that tolerates missing log K at other points
ISOTHERMAL_TEMPERATURE = 25.0


@dataclass
class Closure:
    """Species the basis can form, each list in database file order.

    Attributes:
        secondaries: Aqueous complexes.
        gases: Gases, including intermediates such as O2(g).
        minerals: Minerals.
        dropped: (species, reason) for species removed by the temperature rule,
            or because they depend on a removed species.
    """

    secondaries: list[str] = field(default_factory=list)
    gases: list[str] = field(default_factory=list)
    minerals: list[str] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)

    def species(self) -> set[str]:
        """Every secondary, gas and mineral in the closure."""
        return {*self.secondaries, *self.gases, *self.minerals}


class ReactionGraph:
    """Queries over the species and reactions of one database.

    Attributes:
        db: The database.
        ingredients: Product name to its reactants and coefficients.
        consumers: Species name to the products of the reactions that use it.
    """

    def __init__(self, db: Database):
        """Index the reactions of db."""
        self.db = db
        self.ingredients: dict[str, dict[str, float]] = {
            name: reaction.stoich for name, reaction in db.reactions.items()
        }
        self.consumers: dict[str, set[str]] = {}
        for product, stoich in self.ingredients.items():
            for reactant in stoich:
                self.consumers.setdefault(reactant, set()).add(product)
        self._traced: dict[tuple[frozenset[str], bool], dict[str, frozenset[str]]] = {}

    def primaries_for(
        self, species: str, basis: set[str] | None = None, redox: bool = False
    ) -> set[str]:
        """Trace a species back, through its reactions, to the primaries it needs.

        Tracing stops at basis members and at database primaries. A dual-role
        species (a primary that also has a reaction, e.g. Fe+++ or HS-) stops as
        a primary when redox is off and is traced through its reaction when it
        is on. A gas is always traced, so O2(g) leads to O2(aq).

        Args:
            species: Species to trace.
            basis: Names to stop at; None stops at every database primary.
            redox: Whether dual-role species are traced through their reactions.

        Returns:
            The primaries the species is made from, H2O included when used.

        Raises:
            KeyError: The species, or one of its reactants, is not in the database.
        """
        basis = frozenset(self.db.primaries if basis is None else basis)
        memo = self._traced.setdefault((basis, redox), {})
        return set(self._trace(species, basis, redox, memo, frozenset()))

    def _trace(
        self,
        species: str,
        basis: frozenset[str],
        redox: bool,
        memo: dict[str, frozenset[str]],
        visiting: frozenset[str],
    ) -> frozenset[str]:
        """Recursive step of primaries_for; visiting guards against cycles."""
        if species in memo:
            return memo[species]
        reaction = self.db.reactions.get(species)
        is_primary = species in self.db.primaries
        # Check if we should STOP tracing and treat `species` as a base ingredient:
        # 1. `species in basis`: Reached one of the user's target starting ingredients.
        # 2. `reaction is None`: No recipe/reaction exists to make it
        # (it's already a raw ingredient or invalid).
        # 3. `species in visiting`: Cycle guard — we already saw this node on the current path
        # (prevents infinite loops).
        # 4. `is_primary and reaction.kind != "gas" and not redox`:
        #    Some species (like Fe+++) are listed as raw ingredients AND also have a recipe to make them from
        #    other ingredients (e.g., Fe++ + O2). When `redox=False` (ignore electron-transfer reactions),
        #    stop here and treat it as a raw ingredient. Gases (like O2(g)) always keep tracing back to O2(aq).
        if (
            species in basis
            or reaction is None
            or species in visiting
            or (is_primary and reaction.kind != "gas" and not redox)
        ):
            # Sanity check: if we stopped because `reaction is None`, the species MUST be a valid raw
            # ingredient in the database or in `basis`. Otherwise, it's a typo / unknown species.
            if not is_primary and species not in basis:
                raise KeyError(f"{species!r} is not in {self.db.path.name}")

            # Base case: this species cannot (or should not) be broken down further; return itself.
            traced = frozenset({species})
        else:
            # Recursive case (DFS): break `species` down into its reactants (ingredients),
            # trace each ingredient back to its raw sources, and combine all results into one set.
            # `visiting | {species}` creates a new path-history set so sibling branches don't interfere.
            traced = frozenset().union(
                *(
                    self._trace(reactant, basis, redox, memo, visiting | {species})
                    for reactant in reaction.stoich
                )
            )
        # Cache the result so we never have to recompute this species under the same settings
        memo[species] = traced
        return traced

    def closure(
        self, basis: set[str], redox: bool = False, excluded: set[str] = frozenset()
    ) -> Closure:
        """Forward AND-closure: every species whose reaction the basis can fire.

        A counter per reaction counts its missing reactants down; the reaction
        fires at zero. Non-primary intermediates (OH-, O2(g), ...) fire like any
        other species and then feed the reactions that use them. A basis member
        is a primary and never fires through its own reaction.

        Args:
            basis: Present primaries, H2O included.
            redox: Add O2(aq) to the basis.
            excluded: Products that must not fire, e.g. those without log K data.

        Returns:
            The closure, with an empty dropped list.
        """
        present = set(basis) | ({REDOX_PRIMARY} if redox else set())
        missing = {
            product: len(set(stoich) - present)
            for product, stoich in self.ingredients.items()
            if product not in present and product not in excluded
        }
        queue = deque(product for product, count in missing.items() if count == 0)
        fired = set(queue)
        while queue:
            species = queue.popleft()
            for product in self.consumers.get(species, ()):
                # Skip products we are ignoring (not in `missing`) or have already triggered.
                # In a strict DAG `product in fired` is unreachable, so this acts as a cycle guard
                # to prevent cyclic reactions in the database from decrementing `missing` below 0.
                if product not in missing or product in fired:
                    continue
                missing[product] -= 1
                if missing[product] == 0:
                    fired.add(product)
                    queue.append(product)
        result = Closure()
        lists = {
            "secondary": result.secondaries,
            "gas": result.gases,
            "mineral": result.minerals,
        }
        for name, reaction in self.db.reactions.items():
            if name in fired:
                lists[reaction.kind].append(name)
        return result

    def available(self, basis: set[str], redox: bool, temperature: float) -> Closure:
        """Closure after the temperature rule, PFLOTRAN's DatabaseCheckLegitimateLogKs.

        At 25 degC (the isothermal case) a reaction needs log K at 25 degC; at any
        other temperature it needs log K at every database temperature. A log K
        of 500 means no data. A reaction without data is excluded and the
        closure re-run, so nothing downstream fires from it.

        Args:
            basis: Present primaries, H2O included.
            redox: Add O2(aq) to the basis.
            temperature: Run temperature, degC.

        Returns:
            The filtered closure; dropped gives each removed species and why.
        """
        # compare it at the very end to see what got wiped out
        first = self.closure(basis, redox)
        # species directly disqualified due to missing log K data (fed back into closure())
        excluded: set[str] = set()
        # final report mapping EVERY removed species -> human-readable reason (direct + indirect)
        dropped: dict[str, str] = {}
        # the surviving closure after each round of pruning invalid reactions
        current = first
        while True:
            invalid = {
                name: reason
                for name in current.species()
                if (reason := self._missing_log_k(self.db.reactions[name], temperature))
            }
            if not invalid:
                break
            dropped.update(invalid)
            excluded |= set(invalid)
            current = self.closure(basis, redox, excluded)
        remaining = current.species()

        # Find species that had valid log K data themselves, but were indirectly wiped out
        # because one or more of their upstream reactants got dropped.
        for name in self.db.reactions:
            if (
                name in first.species()
                and name not in remaining
                and name not in dropped
            ):
                # Identify which required reactants disappeared during pruning
                lost = sorted(
                    reactant
                    for reactant in self.ingredients[name]
                    if reactant in first.species() and reactant not in remaining
                )
                dropped[name] = f"needs {', '.join(lost)}, which was dropped"
        current.dropped = [
            (name, dropped[name]) for name in self.db.reactions if name in dropped
        ]
        return current

    def _missing_log_k(self, reaction: Reaction, temperature: float) -> str | None:
        """Why a reaction fails the temperature rule, or None if it passes."""
        points = zip(self.db.temperatures, reaction.log_k)
        if temperature == ISOTHERMAL_TEMPERATURE:
            points = ((t, log_k) for t, log_k in points if t == ISOTHERMAL_TEMPERATURE)
        missing = [t for t, log_k in points if abs(log_k) == MISSING_LOG_K]
        if not missing:
            return None
        return f"no log K at {', '.join(f'{t:g}' for t in missing)} degC"
