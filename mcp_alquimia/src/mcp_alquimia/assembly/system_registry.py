"""Assembled systems the server has written, looked up by system id like a case.

assemble validates a SystemRequest, writes its PFLOTRAN input under the
repository's build directory and returns a system id. setup and get_chemistry
then accept that id where they accept a case name. assemble owns what exists
(species, minerals, gases, redox and temperature); setup owns run-time state
(DESIGN.md §5).
"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import threading
from typing import Any

from ..cases.registry import ENGINES, PFLOTRAN, CaseSpec, EngineInput
from ..requests.setup import SetupRequest
from ..utils.artifacts import write_json, write_text
from .assemble_spec import SystemRequest, SystemSpec, build_spec
from .render_pflotran import render_pflotran

# Prefix that marks a case name as a system id
SYSTEM_ID_PREFIX = "sys-"
# Hex digits of the request hash kept in a system id
_ID_DIGITS = 10


@dataclass(frozen=True)
class AssembledSystem:
    """One assembled system.

    Attributes:
        system_id: Id returned by assemble.
        spec: The validated system.
        input_path: Absolute path of its PFLOTRAN input.
    """

    system_id: str
    spec: SystemSpec
    input_path: Path

    def case(self) -> CaseSpec:
        """The system as a case with one PFLOTRAN input, for staging and get_chemistry."""
        return CaseSpec(
            self.system_id,
            (EngineInput(PFLOTRAN, str(self.input_path)),),
            "Assembled from a database.",
        )


def system_id(request: SystemRequest, database: Path) -> str:
    """Id of a request: a hash of the normalized request and the database path.

    The same request always gives the same id; gas order does not matter.
    """
    normalized = request.model_dump(mode="json")
    # Json sort_keys can't handle list
    normalized["gases"] = sorted(normalized["gases"])
    text = json.dumps([normalized, str(database)], sort_keys=True)
    return SYSTEM_ID_PREFIX + hashlib.sha256(text.encode()).hexdigest()[:_ID_DIGITS]


class SystemStore:
    """The systems assembled during this server process.

    Ids last for the life of the process; the files stay under root.

    Attributes:
        root: Directory holding one subdirectory per system.
    """

    def __init__(self, root: Path):
        """Configure a store without creating files."""
        self.root = Path(root).resolve()
        self._systems: dict[str, AssembledSystem] = {}
        self._lock = threading.Lock()

    def assemble(self, request: SystemRequest) -> dict[str, Any]:
        """Validate a request and write its PFLOTRAN input; a rejected one writes nothing.

        The input goes to root/<system_id>/<system_id>.in, next to
        system_request.json, which records the request.

        Returns:
            system_id, primaries, secondaries, gases, minerals (names), dropped
            ({species: reason}) and warnings.

        Raises:
            ValueError: The request is invalid; every error is listed.
            OSError: The database cannot be read or the input cannot be written.
        """
        # TODO: Select database
        spec = build_spec(request)
        new_id = system_id(request, spec.database)
        directory = self.root / new_id
        input_path = directory / f"{new_id}.in"
        with self._lock:
            directory.mkdir(parents=True, exist_ok=True)
            write_text(input_path, render_pflotran(spec))
            write_json(directory / "system_request.json", request.model_dump(mode="json"))
            self._systems[new_id] = AssembledSystem(new_id, spec, input_path)
        return {
            "system_id": new_id,
            "primaries": spec.primaries,
            "secondaries": spec.secondaries,
            "gases": spec.gases,
            "minerals": list(spec.minerals),
            "dropped": dict(spec.dropped),
            "warnings": spec.warnings,
        }

    def owns(self, name: str) -> bool:
        """Whether a case name is a system id, known or not."""
        return name.startswith(SYSTEM_ID_PREFIX)

    def get(self, name: str) -> AssembledSystem:
        """Look up a system by id.

        Raises:
            ValueError: The id is unknown to this server process.
        """
        with self._lock:
            system = self._systems.get(name)
        if system is None:
            raise ValueError(
                f"Unknown system id {name!r}; ids last for the server process, so call "
                "assemble again"
            )
        return system

    def case(self, name: str, engine: str) -> CaseSpec:
        """The system as a case on one engine.

        Raises:
            ValueError: The id is unknown or the engine is not PFloTran.
        """
        system = self.get(name)
        if ENGINES.get(engine.lower(), engine) != PFLOTRAN:
            raise ValueError(
                f"Assembled systems run on {PFLOTRAN} only; use engine {PFLOTRAN}"
            )
        return system.case()

    def fit_request(self, name: str, request: SetupRequest | None) -> SetupRequest:
        """Apply the system's temperature to a setup request.

        assemble owns the temperature: it decides which species exist and whether
        NONISOTHERMAL is written, so setup may not set it at all.

        Raises:
            ValueError: The request sets temperature, even to the system's value.
        """
        temperature = self.get(name).spec.temperature
        request = request or SetupRequest()
        if "temperature" in request.model_fields_set:
            raise ValueError(
                f"temperature is set by assemble for system {name} ({temperature:g} degC); "
                "remove it from setup's request, or call assemble again with "
                f"temperature={request.temperature:g}"
            )
        # Fields already validated; temperature stays out of the client-set fields
        # so functionality_warning does not report it as the client's
        values = {name: getattr(request, name) for name in SetupRequest.model_fields}
        return SetupRequest.model_construct(
            request.model_fields_set, **{**values, "temperature": temperature}
        )
