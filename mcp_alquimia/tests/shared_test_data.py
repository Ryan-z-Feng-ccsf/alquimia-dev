"""Benchmark cases and other values shared by several test modules."""

from dataclasses import dataclass
import functools

from mcp_alquimia.assembly.assemble_spec import SystemRequest
from mcp_alquimia.cases.registry import CRUNCHFLOW, ONNX, PFLOTRAN, CaseSpec, EngineInput, get_case
from mcp_alquimia.requests.setup import SetupRequest


CALCITE_SHORT = "calcite-short"
CALCITE_CO2 = "calcite-co2"
CALCITE_VF = "calcite-vf"
GENERAL_REACTION = "general-reaction"
ION_EXCHANGE_VALOCCHI = "ion-exchange-valocchi"
ISOTHERMS = "isotherms"
MICROBIAL = "microbial"
SURFACE_COMPLEXATION_2 = "surface-complexation-2"

# A database-first assembly request equivalent to calcite-short-pflotran.in
CALCITE_SHORT_ASSEMBLY = {
    "primaries": {
        "HCO3-": {"type": "T", "value": 1e-5},
        "Ca++": {"type": "T", "value": 1e-5},
        "H+": {"type": "T", "value": -1e-5},
    },
    "minerals": {
        "Calcite": {
            "rate_constant": 1e-9,
            "volume_fraction": 0.2,
            "surface_area": 100.0
        }
    },
}


def calcite_short_request(**changes) -> SystemRequest:
    """The calcite-short assembly request, with top-level fields replaced."""
    return SystemRequest.model_validate({**CALCITE_SHORT_ASSEMBLY, **changes})


# Time stepping of calcite-short-pc-pflotran.cfg
CALCITE_SHORT_DT = 5.0
CALCITE_SHORT_STEPS = 50

# ONNX models are not served by list_cases; this mirrors ex8-nn-batch1.cfg for tests.
ONNX_EX8 = CaseSpec(
    "ex8-nn-batch1",
    (EngineInput(ONNX, "onnx/ex8_nn_batch1.json"),),
    dt=864000.0,
    max_steps=100)


@dataclass(frozen=True)
class EngineCase:
    """Describe a benchmark independently of its native or Python test layer.

    Attributes:
        name: Readable pytest case ID.
        case: Registered case name or test-defined case.
        engine: Engine of the case to run.
        config: Original-driver cfg stem under benchmarks/batch_chem.
        max_steps: Expected default number of reaction steps.
        request: Settings the benchmark needs beyond the defaults.
    """

    name: str
    case: str | CaseSpec
    engine: str
    config: str
    max_steps: int
    request: SetupRequest | None = None

    @property
    def spec(self):
        """The case definition, registered or test-defined."""
        return get_case(self.case) if isinstance(self.case, str) else self.case

    @property
    def prepare(self):
        """Stage inputs and return native setup arguments: (repository, run_dir)."""
        # Imported here: scripts/ is on the path only under pytest, and scripts that
        # import this module, such as smoke_container.py, run without it
        from run_batch_chem_case import prepare_case

        return functools.partial(
            prepare_case, case=self.case, engine=self.engine, request=self.request)

    @property
    def run(self):
        """Execute the benchmark: (repository, executable, run_dir, **options)."""
        from run_batch_chem_case import run_batch_chem_case

        return functools.partial(
            run_batch_chem_case, case=self.case, engine=self.engine, request=self.request)

    @property
    def config_name(self):
        """Original-driver config under benchmarks/batch_chem."""
        return f"{self.config}.cfg"


ENGINE_CASES = (
    EngineCase("pflotran-calcite", CALCITE_SHORT, PFLOTRAN, "pflotran/calcite-short-pc-pflotran", 50),
    EngineCase("crunchflow-calcite", CALCITE_SHORT, CRUNCHFLOW, "crunchflow/calcite-short-cc-crunch", 50),
    # ex8-nn-batch1.cfg runs at porosity 0.25
    EngineCase("onnx-ex8", ONNX_EX8, ONNX, "onnx/ex8-nn-batch1", 100,
               SetupRequest(porosity=0.25)),
)
