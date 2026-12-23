"""Exercise MCP discovery, session ownership, and failures without native engines.

Run the npx @modelcontextprotocol/inspector uv run run_container.py for more info
"""

import json
import threading

import anyio
from mcp import Client
import pytest

from mcp_alquimia.cases.registry import CRUNCHFLOW, ONNX, PFLOTRAN
from mcp_alquimia.server.app import create_server
from mcp_alquimia.simulation.engine_client import EngineProcessError
from mcp_alquimia.simulation.sessions import SessionManager

from fake_engine_process import FakeEngineProcess
from shared_test_data import (
    CALCITE_CO2,
    CALCITE_SHORT,
    CALCITE_SHORT_ASSEMBLY,
    ISOTHERMS,
    MICROBIAL,
    SURFACE_COMPLEXATION_2,
)

pytestmark = pytest.mark.anyio


async def test_discovery_and_missing_runtime(call, repository_root, tmp_path):
    """Discovery needs no compiled runtime; setup returns an actionable error."""
    manager = SessionManager(repository_root, tmp_path / "missing", tmp_path / "runs")
    async with Client(create_server(manager)) as client:
        listing = await client.list_tools()
        tools = {tool.name: tool for tool in listing.tools}
        assert set(tools) == {
            "list_cases",
            "search_database",
            "assemble",
            "get_chemistry",
            "setup",
            "react",
            "get_speciation",
            "close",
            "search_docs",
            "read_doc"
        }
        assert tools["setup"].input_schema["properties"]["case"]["type"] == "string"
        assert "request" in tools["setup"].input_schema["properties"]
        # time_config has a default value
        assert "time_config" not in tools["react"].input_schema.get("required", [])
        names = set((await call(client, "list_cases"))["cases"])
        # Check subset; cfg stems and ONNX fixtures are not served
        assert {CALCITE_SHORT, MICROBIAL, CALCITE_CO2} <= names
        assert not {"calcite-short-pc-pflotran", "ex8-nn-batch1"} & names
        error = await client.call_tool("setup", {"case": CALCITE_SHORT, "engine": PFLOTRAN})
        assert error.is_error
        assert "Build it explicitly" in error.content[0].text
        assert not (tmp_path / "runs").exists()


async def test_sessions_lifecycle_isolation_and_disconnect(call, manager):
    """Separate sessions retain separate states; disconnect reaps open processes."""
    async with Client(create_server(manager)) as client:
        first = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        second = await call(client, "setup", case=MICROBIAL, engine=PFLOTRAN)
        a, b = first["session_id"], second["session_id"]
        assert a != b
        limited = await client.call_tool(
            "setup", {"case": CALCITE_SHORT, "engine": CRUNCHFLOW}
        )
        assert limited.is_error and "Session limit" in limited.content[0].text
        # setup applies the initial condition and returns its state
        assert first["state"] == {"pH": 7.0, "aqueous_total": {"H": 1.0}}
        # get_speciation reads the latest state without an engine request
        assert await call(client, "get_speciation", session_id=a) == {
            "time": 0,
            "free_ion_concentration": {"H": 0.5},
            "activity_coefficient": {"H": 0.9},
        }
        assert set(first["time_config"]) == {"dt", "max_steps"}
        assert "time" not in first
        # Simultaneous MCP calls must not interleave writes to the same process.
        async with anyio.create_task_group() as group:
            async def react(dt):
                await call(client, "react", session_id=a, time_config={"dt": dt, "max_steps": 1})
            group.start_soon(react, 2.0)
            group.start_soon(react, 3.0)
        latest = manager._sessions[a].history[-1]
        assert (latest["time"], latest["total_steps"]) == (5, 2)
        assert manager._sessions[b].history[-1]["time"] == 0
        assert (await call(client, "close", session_id=a))["closed"] is True
        assert (await call(client, "close", session_id=a))["closed"] is False
        unknown = await client.call_tool("react", {"session_id": a})
        assert unknown.is_error and "Unknown or closed" in unknown.content[0].text
        # Closing one session releases its slot.
        await call(client, "setup", case=CALCITE_SHORT, engine=CRUNCHFLOW)
    assert all(process.closed for process in FakeEngineProcess.instances)
    assert manager._sessions == {}
    saved = json.loads((manager.run_root / a / "simulation_results.json").read_text())
    assert saved["status"] == "closed"
    assert saved["engine"] == PFLOTRAN
    assert [row["time"] for row in saved["history"]][-1] == 5
    assert len(saved["history"]) == 3


async def test_invalid_arguments_preserve_session(call, manager):
    """Schema errors and invalid dt never reach or invalidate the engine."""
    async with Client(create_server(manager)) as client:
        bad_case = await client.call_tool("setup", {"case": "arbitrary-file"})
        assert bad_case.is_error
        bad_engine = await client.call_tool("setup", {"case": MICROBIAL, "engine": CRUNCHFLOW})
        assert bad_engine.is_error and "no CrunchFlow input" in bad_engine.content[0].text
        assert not manager.run_root.exists()
        setup = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        session_id = setup["session_id"]
        for time_config in ({"dt": -1}, {"dt": 0}, {"dt": True}, {"dt": "5 s"}, {"dt": "inf"},
                            {"max_steps": 0}, {"max_steps": 1.5}, {"max_steps": "1.5"},
                            {"max_steps": True}, {"max_steps": 10001}, {"timestep": 5}):
            result = await client.call_tool(
                "react", {"session_id": session_id, "time_config": time_config})
            assert result.is_error
            assert "time_config" in result.content[0].text
        assert manager._sessions[session_id].history[-1]["time"] == 0


# initialize runs inside setup, so its failure is reported by the setup call
@pytest.mark.parametrize(("operation", "tool"), [
    ("setup", "setup"), ("initialize", "setup"), ("react", "react")])
async def test_native_failure_releases_session_and_keeps_diagnosis(
    call, manager, monkeypatch, operation, tool
):
    """Failed operations release their slot and preserve engine diagnostics."""
    async with Client(create_server(manager)) as client:
        if tool == "setup":
            arguments = {"case": CALCITE_SHORT, "engine": PFLOTRAN}
        else:
            setup = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
            arguments = {"session_id": setup["session_id"], "time_config": {"dt": 5}}
        monkeypatch.setattr(FakeEngineProcess, "fail_operation", operation)
        result = await client.call_tool(tool, arguments)
        assert result.is_error
        assert f"{operation} failed" in result.content[0].text
        assert "engine_output.log" in result.content[0].text
        # Only setup failures carry the advice not to retry an infeasible input
        assert ("rather than retrying it unchanged" in result.content[0].text) == (
            tool == "setup")
        assert all(process.closed for process in FakeEngineProcess.instances)
        assert not manager._sessions
        failures = list(manager.run_root.glob("*/simulation_failure.json"))
        assert len(failures) == 1
        assert json.loads(failures[0].read_text())["operation"] == operation


async def test_cleanup_continues_after_one_close_failure(call, manager, monkeypatch):
    """A shutdown error must not leave other sessions running."""
    async with Client(create_server(manager)) as client:
        await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        await call(client, "setup", case=CALCITE_SHORT, engine=CRUNCHFLOW)
        process = FakeEngineProcess.instances[0]
        def fail_close():
            process.closed = True
            raise EngineProcessError("shutdown failed")
        monkeypatch.setattr(process, "close", fail_close)
    assert all(process.closed for process in FakeEngineProcess.instances)
    assert not manager._sessions


async def test_cancelled_setup_does_not_orphan_process(manager, monkeypatch):
    """An in-flight setup remains owned when its client cancels and disconnects."""
    # Flags to pause and resume the background thread
    started = threading.Event()
    release = threading.Event()
    request = FakeEngineProcess.request # Backup the original normal execution

    # Intercept the 'setup' operation to freeze it mid-flight
    def delayed_request(self, operation, **parameters):
        if operation == "setup":
            started.set()   # 1. Notify main thread that setup has begun
            assert release.wait(timeout=5)  # 2. Freeze here until main thread releases it
        return request(self, operation, **parameters)

    monkeypatch.setattr(FakeEngineProcess, "request", delayed_request)
    async with Client(create_server(manager)) as client:
        async with anyio.create_task_group() as group:
            async def setup():
                await client.call_tool("setup", {"case": CALCITE_SHORT, "engine": PFLOTRAN})
            
            # Start the setup request in the background (another thread)
            # main thread continues
            group.start_soon(setup)
            
            # Wait until the background thread gets stuck at our freeze point
            with anyio.fail_after(5):
                while not started.is_set():
                    await anyio.sleep(0.001)
                    
            # Simulate a client disconnect by cancelling the task mid-flight
            group.cancel_scope.cancel()
            
            # Unfreeze the thread so the system can handle the cancellation and clean up
            release.set()
    # Verify the system cleaned up properly
    assert len(FakeEngineProcess.instances) == 1
    assert FakeEngineProcess.instances[0].closed
    assert not manager._sessions


async def test_setup_request_overrides_and_is_recorded(call, manager):
    """A client request overrides benchmark defaults and is saved with the session."""
    async with Client(create_server(manager)) as client:
        session = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN,
                             request={"temperature": 60.0, "porosity": 0.3})
        setup_arguments = FakeEngineProcess.instances[0].setup_arguments
        assert setup_arguments["temperature"] == 60.0 and setup_arguments["porosity"] == 0.3
        assert setup_arguments["water_density"] == 997.16 and setup_arguments["engine"] == PFLOTRAN
        assert session["settings"] == {
            key: value for key, value in setup_arguments.items()
            if key not in ("engine", "input_file", "condition_name")}
        assert (session["case"], session["engine"]) == (CALCITE_SHORT, PFLOTRAN)
        assert session["units"]["aqueous_total"] == "mol/L water"
        assert set(session) == {
            "session_id",
            "case",
            "engine",
            "settings",
            "time_config",
            "units",
            "state"
        }
        run_dir = manager.run_root / session["session_id"]
        saved = json.loads((run_dir / "simulation_request.json").read_text())
        assert saved["request"] == {"temperature": 60.0, "porosity": 0.3}


async def test_invalid_request_is_rejected_before_launch(manager):
    """Bad fields fail without creating a run directory or process."""
    async with Client(create_server(manager)) as client:
        for request in ({"input_file": "/etc/passwd"}, {"porosity": 2}, {"water_density": "heavy"},
                        {"water_density": True}, {"water_density": "true"}, {"porosity": "2"}, {"condition_name": ""}):
            error = await client.call_tool(
                "setup", {"case": CALCITE_SHORT, "engine": PFLOTRAN, "request": request}
            )
            assert error.is_error
        assert FakeEngineProcess.instances == []
        assert not manager.run_root.exists() or not any(manager.run_root.iterdir())


async def test_setup_schema_exposes_the_typed_request(manager):
    """The agent can read the allowed request fields, and no others, from the tool schema."""
    async with Client(create_server(manager)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["setup"].input_schema
        request = schema["$defs"]["SetupRequest"]
        assert set(request["properties"]) == {
            "water_density",
            "porosity",
            "temperature",
            "aqueous_pressure",
            "volume",
            "saturation",
            "condition_name",
            "chemistry"
        }
        assert set(schema["$defs"]["ChemistryRequest"]["properties"]) == {
            "aqueous",
            "minerals",
            "rates"
        }
        assert schema["required"] == ["case", "engine"]
        # Numeric strings are accepted server-side but never advertised to the agent.
        assert request["properties"]["temperature"]["type"] == "number"
        assert schema["$defs"]["ChemistryRequest"]["properties"]["aqueous"][
            "additionalProperties"]["type"] == "number"
        # Optional fields are advertised as their type; omitting them means "no change"
        time_config = tools["react"].input_schema["$defs"]["TimeConfigRequest"]["properties"]
        assert time_config["dt"] == {
            "exclusiveMinimum": 0,
            "type": "number",
            "description": "Seconds per reaction step."
        }
        assert (time_config["max_steps"]["type"], time_config["max_steps"]["maximum"]) == (
            "integer", 10000)
        # Ranges use standard JSON Schema keywords
        assert request["properties"]["porosity"]["exclusiveMinimum"] == 0
        assert request["properties"]["porosity"]["maximum"] == 1
        assert schema["properties"]["engine"]["enum"] == [PFLOTRAN, CRUNCHFLOW]
        assert request["additionalProperties"] is False
        assert "request" not in schema.get("required", [])


async def test_tools_are_described_from_docstrings_only(manager):
    """The model sees each docstring's summary and Args, and no developer notes or titles."""

    def keys(node):
        """Every key anywhere in a schema, skipping the names in properties and $defs."""
        if isinstance(node, list):
            return set().union(*map(keys, node)) if node else set()
        if not isinstance(node, dict):
            return set()
        found = set()
        for key, value in node.items():
            found.add(key)
            values = value.values() if key in ("properties", "$defs") else [value]
            found |= set().union(*map(keys, values)) if values else set()
        return found

    async with Client(create_server(manager)) as client:
        for tool in (await client.list_tools()).tools:
            assert "\n" not in tool.description and "Args:" not in tool.description, tool.name
            for name, parameter in tool.input_schema.get("properties", {}).items():
                assert parameter.get("description"), (tool.name, name)
            assert not keys(tool.input_schema) & {"title", "gt", "ge", "lt", "le", "propertyNames"}
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        setup_request = tools["setup"].input_schema["$defs"]["SetupRequest"]
        # Developer rationale below a model docstring's first paragraph is not sent
        assert setup_request["description"] == "Session settings; omitted fields keep the defaults shown."
        assert "doc_id" in tools["read_doc"].input_schema["properties"]["doc_id"]["description"]


async def test_chemistry_is_listed_and_patched_into_the_session_input(call, manager):
    """get_chemistry shows one input's values; setup patches only that engine's staged input."""
    async with Client(create_server(manager)) as client:
        chemistry = await call(client, "get_chemistry", case=CALCITE_SHORT, engine=CRUNCHFLOW)
        assert (chemistry["engine"], chemistry["rates"]) == (CRUNCHFLOW, {"Calcite": 1e-9})
        assert chemistry["units"]["rates"] == "mol/m^2/s"
        session = await call(client, "setup", case=CALCITE_SHORT, engine=CRUNCHFLOW,request={
            "chemistry": {"minerals": {"Calcite": {"volume_fraction": 0.1}}}})
        run_dir = manager.run_root / session["session_id"]
        # Only the CrunchFlow benchmark directory is staged
        assert not (run_dir / "calcite-short-pflotran.in").exists()
        assert "Calcite          0.1      bulk_surface_area 100.0" in (
            run_dir / "calcite-short-crunch.in").read_text()
        saved = json.loads((run_dir / "simulation_request.json").read_text())
        assert saved["engine"] == CRUNCHFLOW
        assert saved["request"]["chemistry"]["minerals"] == {
            "Calcite": {"volume_fraction": 0.1}}
        # Species B is defined only in the PFLOTRAN isotherms input
        assert "B" in (await call(client, "get_chemistry", case=ISOTHERMS,
                                  engine=PFLOTRAN))["aqueous"]
        refused = await client.call_tool("setup", {
            "case": ISOTHERMS, "engine": CRUNCHFLOW,
            "request": {"chemistry": {"aqueous": {"B": 1e-3}}}})
        assert refused.is_error and "no aqueous species 'B'" in refused.content[0].text
        accepted = await call(client, "setup", case=ISOTHERMS, engine=PFLOTRAN,
                              request={"chemistry": {"aqueous": {"B": 1e-3}}})
        assert accepted["engine"] == PFLOTRAN
        assert len(FakeEngineProcess.instances) == 2


async def test_chemistry_limits_reject_before_launch_and_warn_when_atypical(call, manager):
    """PH 19 never reaches an engine; pH 13 runs and the response says it is atypical."""
    async with Client(create_server(manager)) as client:
        chemistry = await call(
            client,
            "get_chemistry",
            case=SURFACE_COMPLEXATION_2,
            engine=PFLOTRAN
        )
        assert chemistry["limits"]["pH"]["max"] == 14.0
        refused = await client.call_tool(
            "setup",
            {
            "case": SURFACE_COMPLEXATION_2, "engine": PFLOTRAN,
            "request": {"chemistry": {"aqueous": {"H+": 19}}}
            }
        )
        assert refused.is_error and "allowed range [0, 14]" in refused.content[0].text
        assert FakeEngineProcess.instances == []
        session = await call(
            client,
            "setup",
            case=SURFACE_COMPLEXATION_2,
            engine=PFLOTRAN,
            request={"chemistry": {"aqueous": {"H+": 13}}}
        )
        assert "H+ (pH constraint) 13" in session["warnings"][0]
        saved = json.loads(
            (manager.run_root / session["session_id"] / "simulation_request.json").read_text())
        assert saved["warnings"] == session["warnings"]
        plain = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        assert "warnings" not in plain


async def test_numeric_strings_and_quoted_names_from_small_models_are_accepted(call, manager):
    """Quoted numbers and backticked names, as local models send them, run like typed ones."""
    async with Client(create_server(manager)) as client:
        session = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN, request={
            "temperature": " 60 ", "chemistry": {"aqueous": {"`Ca++`": "1e-10"}}})
        run_dir = manager.run_root / session["session_id"]
        saved = json.loads((run_dir / "simulation_request.json").read_text())
        assert saved["request"]["temperature"] == 60.0
        assert saved["request"]["chemistry"]["aqueous"] == {"Ca++": 1e-10}
        session_id = session["session_id"]
        await call(
            client,
            "react",
            session_id=session_id,
            time_config={"dt": "1.d1", "max_steps": "1e2"}
        )
        assert FakeEngineProcess.instances[0].steps == 100
        assert FakeEngineProcess.instances[0].time == 1000.0
        duplicate = await client.call_tool("setup", {
            "case": CALCITE_SHORT, "engine": PFLOTRAN,
            "request": {"chemistry": {"aqueous": {"Ca++": 1e-3, "`Ca++`": "1e-10"}}}})
        assert duplicate.is_error and "name the same entry" in duplicate.content[0].text
        with_unit = await client.call_tool("setup", {
            "case": CALCITE_SHORT, "engine": PFLOTRAN,
            "request": {"chemistry": {"aqueous": {"Ca++": "1e-10 mol/L"}}}})
        assert with_unit.is_error and "bare number" in with_unit.content[0].text
        assert len(FakeEngineProcess.instances) == 1


async def test_unknown_initial_condition_is_refused(manager):
    """Only conditions the input defines are accepted, before any engine starts."""
    async with Client(create_server(manager)) as client:
        refused = await client.call_tool("setup", {
            "case": CALCITE_SHORT, "engine": PFLOTRAN,
            "request": {"condition_name": "driver_ic"}
            }
        )
        assert refused.is_error and "valid: initial" in refused.content[0].text
        assert FakeEngineProcess.instances == []


async def test_time_config_overrides_dt_and_max_steps(call, manager):
    """One react runs max_steps steps of dt in one engine request; overrides persist."""
    async with Client(create_server(manager)) as client:
        session = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        defaults_time_config = session["time_config"]
        session_id = session["session_id"]
        default_time = defaults_time_config["dt"] * defaults_time_config["max_steps"]
        reacted = await call(client, "react", session_id=session_id)
        assert reacted == {
            "time": default_time,
            "steps": defaults_time_config["max_steps"],
            "total_steps": defaults_time_config["max_steps"],
            "dt": defaults_time_config["dt"],
            "state": {"pH": 7.0, "aqueous_total": {"H": 1.0}},
        }
        reacted = await call(client, "react", session_id=session_id,
                             time_config={"dt": 7.5, "max_steps": 3})
        assert (reacted["dt"], reacted["steps"]) == (7.5, 3)
        assert reacted["total_steps"] == defaults_time_config["max_steps"] + 3
        # Both overrides persist for the next call
        reacted = await call(client, "react", session_id=session_id)
        # 7.5 * 3 * 2 = 45
        assert reacted["time"] == default_time + 45
        reacted = await call(client, "react", session_id=session_id, time_config={"max_steps": 1})
        # 45 + 7.5
        assert (reacted["dt"], reacted["time"]) == (7.5, default_time + 52.5)
        # Each react call is one engine request and one history entry
        process = FakeEngineProcess.instances[0]
        # 3 + 3 + 1
        assert process.steps == defaults_time_config["max_steps"] + 7
        operations = (manager.run_root / session_id / "operations.jsonl").read_text().splitlines()
        assert json.loads(operations[-1]) == {"operation": "react", "dt": 7.5, "max_steps": 1}
        # 1 initialize + 4 react
        assert len(operations) == 5


async def test_unknown_tool_arguments_are_rejected(call, manager):
    """Retired or misspelled arguments fail instead of running with defaults."""
    async with Client(create_server(manager)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert all(tool.input_schema["additionalProperties"] is False for tool in tools.values())
        setup = await call(client, "setup", case=CALCITE_SHORT, engine=PFLOTRAN)
        session_id = setup["session_id"]
        for extra in ({"dt": 5}, {"timestep": 5}, {"max_steps": 2}):
            result = await client.call_tool("react", {"session_id": session_id, **extra})
            assert result.is_error
            assert next(iter(extra)) in result.content[0].text
        result = await client.call_tool(
            "setup", {"case": CALCITE_SHORT, "engine": PFLOTRAN, "dt": 1})
        assert result.is_error
        assert FakeEngineProcess.instances[0].steps == 0
        # Only 1 engine instance was setup
        assert len(FakeEngineProcess.instances) == 1


async def test_validation_error_becomes_tool_error_with_field_details(manager, monkeypatch):
    """A ValidationError raised behind the tool boundary is reported, not a crash."""
    from mcp_alquimia.requests.time_config import TimeConfigRequest

    def react(session_id, time_config):
        TimeConfigRequest.model_validate({"dt": -1, "extra": 1})

    monkeypatch.setattr(manager, "react", react)
    async with Client(create_server(manager)) as client:
        result = await client.call_tool("react", {"session_id": "x"})
        assert result.is_error
        text = result.content[0].text
        assert "Invalid TimeConfigRequest" in text and "dt:" in text and "extra:" in text
        assert (await client.call_tool("list_cases")).is_error is False


@pytest.mark.parametrize("request_body", [{"dt": 5.0}, {"max_steps": 2}])
async def test_setup_rejects_time_config_fields(manager, request_body):
    """Dt and max_steps belong to react's time_config, not setup's request."""
    async with Client(create_server(manager)) as client:
        result = await client.call_tool(
            "setup", {"case": CALCITE_SHORT, "engine": PFLOTRAN, "request": request_body})
        assert result.is_error
        assert FakeEngineProcess.instances == []


@pytest.mark.parametrize("engine", ["pflotran", ONNX, [PFLOTRAN], None])
async def test_engine_is_required_and_spelled_exactly(manager, engine):
    """Setup and get_chemistry need one exact engine name before any engine starts."""
    async with Client(create_server(manager)) as client:
        for tool in ("setup", "get_chemistry"):
            arguments = {"case": CALCITE_SHORT}
            if engine is not None:
                arguments["engine"] = engine
            result = await client.call_tool(tool, arguments)
            assert result.is_error and "engine" in result.content[0].text, tool
        assert FakeEngineProcess.instances == []
        assert not manager.run_root.exists()


async def test_assembled_system_runs_through_get_chemistry_and_setup(call, manager):
    """search_database, assemble, then the system id works as a case on PFloTran."""
    async with Client(create_server(manager)) as client:
        found = await call(
            client,
            "search_database",
            primaries=["Ca++", "HCO3-"],
            kind="minerals",
            name_contains="calcite"
        )
        built = await call(client, "assemble", request=CALCITE_SHORT_ASSEMBLY)
        system_id = built["system_id"]
        chemistry = await call(client, "get_chemistry", case=system_id, engine=PFLOTRAN)
        session = await call(client, "setup", case=system_id, engine=PFLOTRAN)
        refused = await client.call_tool("setup", {"case": system_id, "engine": CRUNCHFLOW})
        cases = await call(client, "list_cases")

    run_dir = manager.run_root / session["session_id"]
    assert "Calcite" in found["minerals"], "search lists what assemble accepts"
    assert chemistry["rates"] == {"Calcite": 1e-9}, "assembled rate read back"
    assert (run_dir / f"{system_id}.in").is_file(), "the assembled input is staged"
    assert FakeEngineProcess.instances[0].setup_arguments["input_file"] == f"{system_id}.in", (
        "the engine reads the assembled input"
    )
    assert refused.is_error and "PFloTran only" in refused.content[0].text, "engine refused"
    assert system_id not in cases["cases"], "list_cases does not list systems"


async def test_assembled_temperature_is_owned_by_assemble(call, manager):
    """Setup runs at the assembled temperature and refuses to set one itself."""
    warm = {**CALCITE_SHORT_ASSEMBLY, "temperature": 60.0}
    async with Client(create_server(manager)) as client:
        system_id = (await call(client, "assemble", request=warm))["system_id"]
        session = await call(client, "setup", case=system_id, engine=PFLOTRAN)
        refused = await client.call_tool(
            "setup",
            {"case": system_id, "engine": PFLOTRAN, "request": {"temperature": 60.0}},
        )

    assert session["settings"]["temperature"] == 60.0, "setup runs at 60 degC"
    assert refused.is_error, "temperature in setup is refused"
    assert "temperature is set by assemble" in refused.content[0].text, "names the owner"


async def test_assembled_mineral_volume_is_checked_against_setup_porosity(call, manager):
    """Assemble accepts 0.6 of solids; setup, which owns porosity, rejects it at 0.5."""
    mineral = CALCITE_SHORT_ASSEMBLY["minerals"]["Calcite"]
    request = {**CALCITE_SHORT_ASSEMBLY, "minerals": {
        "Calcite": {**mineral, "volume_fraction": 0.3},
        "Aragonite": {**mineral, "volume_fraction": 0.3},
    }}
    async with Client(create_server(manager)) as client:
        system_id = (await call(client, "assemble", request=request))["system_id"]
        refused = await client.call_tool("setup", {"case": system_id, "engine": PFLOTRAN})
        accepted = await call(
            client,
            "setup",
            case=system_id,
            engine=PFLOTRAN,
            request={"porosity": 0.3}
        )

    assert refused.is_error, "0.6 + 0.5 exceeds the bulk"
    assert "exceed the bulk volume" in refused.content[0].text, "solid volume check"
    assert accepted["settings"]["porosity"] == 0.3, "a lower porosity fits"


async def test_bad_assemble_request_lists_every_field_error(manager):
    """A rejected request names each field path and writes nothing."""
    request = {
        "primaries": {"Ca++": {"type": "T", "value": 1e-5}},
        "minerals": {"Calcite": {}}
    }
    async with Client(create_server(manager)) as client:
        refused = await client.call_tool("assemble", {"request": request})

    message = refused.content[0].text
    assert refused.is_error, "rejected"
    for path in (
        "primaries.H+",
        "primaries.HCO3-",
        "minerals.Calcite.rate_constant",
        "minerals.Calcite.volume_fraction",
        "minerals.Calcite.surface_area"
    ):
        assert path in message, path
    assert not manager.systems.root.exists(), "nothing written"
