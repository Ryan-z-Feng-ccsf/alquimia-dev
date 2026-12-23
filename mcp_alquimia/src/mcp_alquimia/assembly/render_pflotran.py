"""Write an assembled SystemSpec as the PFLOTRAN input blocks Alquimia reads.

Alquimia reads only OUTPUT, NONISOTHERMAL, CHEMISTRY and CONSTRAINT from a
PFLOTRAN input, so no grid, time or material blocks are written. DATABASE
names the full database by absolute path; PFLOTRAN loads only the species the
input lists.
"""

from .assemble_spec import ConstraintType, SystemSpec

# Name of the single constraint written, read back by chemistry.pflotran.read_pflotran.
CONDITION_NAME = "initial"


def _number(value: float) -> str:
    """A real PFLOTRAN reads exactly (Fortran list input accepts Python's repr)."""
    return repr(float(value))


def _species_block(keyword: str, names: list[str]) -> list[str]:
    """A CHEMISTRY sub-block listing species, one per line."""
    return [f"  {keyword}", *(f"    {name}" for name in names), "  /"]


def render_pflotran(spec: SystemSpec) -> str:
    """Render the PFLOTRAN input text of a system.

    Args:
        spec: Validated system; mineral values are in the MCP's standard units
            (mol/m^2/s, m^3/m^3 and m^2/m^3), written with explicit units.

    Returns:
        Input text with one CONSTRAINT named CONDITION_NAME.
    """
    lines = [] if spec.isothermal else ["NONISOTHERMAL"]
    lines.append("CHEMISTRY")
    lines += _species_block("PRIMARY_SPECIES", spec.primaries)
    lines += _species_block("SECONDARY_SPECIES", spec.secondaries)
    if spec.gases:
        lines += _species_block("PASSIVE_GAS_SPECIES", spec.gases)
    if spec.minerals:
        lines += _species_block("MINERALS", list(spec.minerals))
        lines.append("  MINERAL_KINETICS")
        for name, mineral in spec.minerals.items():
            lines += [
                f"    {name}",
                f"      RATE_CONSTANT {_number(mineral.rate_constant)} mol/m^2-sec",
                "    /",
            ]
        lines.append("  /")
    lines += [
        f"  DATABASE {spec.database}",
        "  LOG_FORMULATION",
        "  ACTIVITY_COEFFICIENTS TIMESTEP",
        "  OUTPUT",
        "    All",
        "    TOTAL",
        "  /",
        "END",
        "",
        f"CONSTRAINT {CONDITION_NAME}",
        "  CONCENTRATIONS",
    ]
    for name in spec.primaries:
        constraint = spec.constraints[name]
        partner = (
            f" {constraint.partner}"
            if constraint.type in (ConstraintType.M, ConstraintType.G)
            else ""
        )
        lines.append(
            f"    {name} {_number(constraint.value)} {constraint.type.value}{partner}"
        )
    lines.append("  /")
    if spec.minerals:
        lines.append("  MINERALS")
        for name, mineral in spec.minerals.items():
            lines.append(
                f"    {name} {_number(mineral.volume_fraction)} "
                f"{_number(mineral.surface_area)} m^2/m^3"
            )
        lines.append("  /")
    lines.append("END")
    return "\n".join(lines) + "\n"
