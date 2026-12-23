"""Benchmark cases served by the MCP server, defined in code instead of driver cfg files.

A case names what to run (one native input per engine); the physical settings
are SetupRequest's defaults, the same for every case, and clients override them
per session. The batch_chem cfg files remain for
the original C driver and are not read here.
"""

from dataclasses import dataclass

# Canonical engine names accepted by the native engine process
PFLOTRAN = "PFloTran"
CRUNCHFLOW = "CrunchFlow"
ONNX = "ONNX"
# Canonical engine names keyed by lowercase.
ENGINES = {"pflotran": PFLOTRAN, "crunchflow": CRUNCHFLOW, "onnx": ONNX}


@dataclass(frozen=True)
class EngineInput:
    """One engine's native input for a case.

    Attributes:
        engine: Canonical engine name, a value of ENGINES.
        input_file: Input path relative to benchmarks/batch_chem; absolute for an
            assembled system (assembly.system_registry).
        conditions: Initial conditions the input defines; the first is the default.
    """

    engine: str
    input_file: str
    # TODO: future extension (API)
    conditions: tuple[str, ...] = ("initial",)


@dataclass(frozen=True)
class CaseSpec:
    """A chemistry system, its engine inputs, and the defaults a session starts from.

    Attributes:
        name: Identifier shown by list_cases.
        inputs: One input per engine the case can run on.
        description: What the system models, for the agent choosing a case.
        dt: Seconds per reaction step.
        max_steps: Reaction steps per react call.
    """

    name: str
    inputs: tuple[EngineInput, ...]
    description: str = ""
    dt: float = 86400.0
    max_steps: int = 50

    @property
    def engines(self) -> list[str]:
        """Names of the engines the case can run on."""
        return [engine_input.engine for engine_input in self.inputs]

    def input_for(self, engine: str) -> EngineInput:
        """Return the case's input for an engine; the name is matched case-insensitively.

        Raises:
            ValueError: The case has no input for the engine.
        """
        name = ENGINES.get(engine.lower(), engine)
        for engine_input in self.inputs:
            if engine_input.engine == name:
                return engine_input
        raise ValueError(
            f"Case {self.name!r} has no {engine} input; available: {', '.join(self.engines)}")


def _pair(stem: str) -> tuple[EngineInput, ...]:
    """Inputs for a system benchmarked on both engines in pflotran/ and crunchflow/."""
    return (
        EngineInput(PFLOTRAN, f"pflotran/{stem}-pflotran.in"),
        EngineInput(CRUNCHFLOW, f"crunchflow/{stem}-crunch.in"),
    )


# Inputs come from the benchmarks' pflotran (pc) and crunch (cc) driver cfgs; every case
# uses the shared physical, dt and max_steps defaults.
CASES = {
    case.name: case
    for case in (
        CaseSpec(
            "calcite-short",
            _pair("calcite-short"),
            "Kinetic calcite dissolution in dilute water over seconds.",
        ),
        CaseSpec(
            "calcite-vf",
            _pair("calcite-vf"),
            "Calcite dissolution in acidic water over years, tracking mineral volume fraction.",
        ),
        CaseSpec(
            "calcite-vf-sa",
            (EngineInput(PFLOTRAN, "pflotran/calcite-vf-sa-pflotran.in"),),
            "calcite-vf with the reactive surface area updated from the volume fraction.",
        ),
        CaseSpec(
            "calcite-co2",
            (EngineInput(CRUNCHFLOW, "crunchflow/calcite-co2-crunch.in"),),
            "Calcite precipitation from water equilibrated with CO2(g), charge balanced on H+.",
        ),
        CaseSpec(
            "ch4-o2",
            (EngineInput(CRUNCHFLOW, "crunchflow/ch4-o2-crunch.in"),),
            "Aqueous kinetic CH4 oxidation by O2, both equilibrated with their gases.",
        ),
        CaseSpec(
            "general-reaction",
            _pair("general-reaction"),
            "First-order aqueous kinetic reaction A(aq) -> B(aq).",
        ),
        CaseSpec(
            "ion-exchange-valocchi",
            _pair("ion-exchange-valocchi"),
            "Na-Ca-Mg cation exchange on a fixed exchange capacity.",
        ),
        CaseSpec(
            "isotherms",
            _pair("isotherms"),
            "Linear, Langmuir and Freundlich sorption isotherms.",
        ),
        CaseSpec(
            "surface-complexation-2",
            _pair("surface-complexation-2"),
            "Zn sorption by equilibrium surface complexation on weak and strong sites.",
        ),
        CaseSpec(
            "microbial",
            (EngineInput(PFLOTRAN, "pflotran/ABCD_microbial.in"),),
            "Monod microbial reaction A + 2B -> 1.5C with product inhibition and biomass decay.",
        ),
    )
}


def get_case(name: str) -> CaseSpec:
    """Look up a case by name.

    Raises:
        ValueError: The name is not a served case.
    """
    try:
        return CASES[name]
    except KeyError:
        raise ValueError(f"Unknown case {name!r}; call list_cases") from None
