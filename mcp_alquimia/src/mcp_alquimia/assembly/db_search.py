"""Find the secondaries, minerals or gases a set of primaries can form.

search_database uses the same basis, redox and temperature rules as
build_spec, so every name it returns can be assembled from those primaries.
"""

from typing import Any, Literal

from .assemble_spec import check_primary_names
from .pflotran_db import Reaction, load_database
from .reaction_graph import PROTON, REDOX_PRIMARY, WATER, ReactionGraph

# The Closure attributes a search lists, named as in SystemSpec.
SearchKind = Literal["secondaries", "minerals", "gases"]


def reaction_text(reaction: Reaction) -> str:
    """One line such as "Calcite + H+ = Ca++ + HCO3-"; negative coefficients go left."""

    def side(terms: list[tuple[str, float]]) -> str:
        return " + ".join(
            name if coefficient == 1 else f"{coefficient:g} {name}"
            for name, coefficient in terms
        )

    left = [(reaction.species, 1.0)] + [
        (name, -coefficient)
        for name, coefficient in reaction.stoich.items()
        if coefficient < 0
    ]
    right = [
        (name, coefficient)
        for name, coefficient in reaction.stoich.items()
        if coefficient > 0
    ]
    return f"{side(left)} = {side(right)}"


def search_database(
    primaries: list[str],
    kind: SearchKind,
    name_contains: str | None = None,
    temperature: float = 25.0,
    redox: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    """List what the primaries form in the packaged database, with each reaction.

    Args:
        primaries: Primary species names; H2O and H+ are always present.
        kind: "secondaries", "minerals" or "gases".
        name_contains: Case-insensitive substring a name must contain.
        temperature: degC; species without log K data there are left out.
        redox: Add O2(aq) to the basis, as SystemRequest.redox does.
        limit: Most names returned.

    Returns:
        "total" (matches before the limit) and kind mapped to {name: reaction},
        in database order.

    Raises:
        ValueError: A primary is unknown, not a primary, or O2(aq) with redox off.
    """
    db = load_database()
    errors: list[str] = []
    check_primary_names(db, primaries, redox, errors)
    if errors:
        raise ValueError("Cannot search:\n- " + "\n- ".join(errors))
    basis = {WATER, PROTON, *primaries} | ({REDOX_PRIMARY} if redox else set())
    available = ReactionGraph(db).available(basis, redox, temperature)
    needle = (name_contains or "").lower()
    names = [name for name in getattr(available, kind) if needle in name.lower()]
    return {
        "total": len(names),
        kind: {name: reaction_text(db.reactions[name]) for name in names[:limit]},
    }
