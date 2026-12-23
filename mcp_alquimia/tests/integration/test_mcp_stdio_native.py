"""Run real MCP stdio clients against all supported precompiled chemistry engines."""

import json
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters
import pytest

from mcp_alquimia.cases.registry import CRUNCHFLOW, PFLOTRAN

from mcp_tool_result import payload
from shared_test_data import (
    CALCITE_CO2,
    CALCITE_SHORT,
    CALCITE_SHORT_ASSEMBLY,
    CALCITE_VF,
    GENERAL_REACTION,
    ION_EXCHANGE_VALOCCHI,
)

pytestmark = [pytest.mark.native, pytest.mark.anyio]


def server_parameters(repository_root, engine_process_executable, tmp_path):
    """Launch the MCP server module over stdio against the prebuilt engine process."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repository_root / "mcp_alquimia/src")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "mcp_alquimia.server.app",
            "--repository", str(repository_root),
            "--executable", str(engine_process_executable),
            "--run-root", str(tmp_path / "runs")
        ],
        env=env,
        cwd=tmp_path,
    )
    return parameters


async def test_stdio_native_assembled_system_reacts_like_its_case(
    repository_root, engine_process_executable, tmp_path
):
    """An assembled calcite-short reacts over stdio exactly like the hand-written case."""
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    time_config = {"dt": 5.0, "max_steps": 10}
    async with Client(parameters, read_timeout_seconds=30) as client:
        built = payload(await client.call_tool("assemble", {"request": CALCITE_SHORT_ASSEMBLY}))
        states = {}
        for case in (built["system_id"], CALCITE_SHORT):
            setup = payload(await client.call_tool("setup", {"case": case, "engine": PFLOTRAN}))
            reacted = payload(
                await client.call_tool(
                    "react", 
                    {"session_id": setup["session_id"], "time_config": time_config}
                )
            )
            states[case] = reacted["state"]
            await client.call_tool("close", {"session_id": setup["session_id"]})

    assembled, original = states[built["system_id"]], states[CALCITE_SHORT]
    assert assembled["pH"] == original["pH"], "same pH after 50 s"
    assert assembled["aqueous_total"] == original["aqueous_total"], "same totals"
    assert assembled["mineral_volume_fraction"] == original["mineral_volume_fraction"], (
        "same calcite volume fraction"
    )


@pytest.mark.parametrize("engine", [PFLOTRAN, CRUNCHFLOW])
async def test_stdio_native_lifecycle(repository_root, engine_process_executable, tmp_path, engine):
    """Discover tools, react twice, and verify cleanup after the client disconnects."""
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    arguments = {"case": CALCITE_SHORT, "engine": engine}
    async with Client(parameters, read_timeout_seconds=30) as client:
        assert len((await client.list_tools()).tools) == 10, "ten tools"
        setup = payload(await client.call_tool("setup", arguments))
        session_id = setup["session_id"]
        # setup applies the initial condition and returns its state
        assert set(setup["state"]["aqueous_total"]) == {"H+", "HCO3-", "Ca++"}
        # One looped request, then a single step
        for time_config in ({"dt": 1.0, "max_steps": 2}, {"dt": 3.0, "max_steps": 1}):
            reacted = payload(await client.call_tool(
                "react", {"session_id": session_id, "time_config": time_config}
                )
            )
            assert reacted["steps"] == time_config["max_steps"]
        assert (reacted["time"], reacted["total_steps"], reacted["dt"]) == (5, 3, 3.0)
        final = reacted["state"]
        # Name-keyed, rounded state: pH to 3 decimals, values to 6 significant digits
        assert final["pH"] == round(final["pH"], 3)
        assert set(final["aqueous_total"]) == {"H+", "HCO3-", "Ca++"}
        assert set(final["mineral_volume_fraction"]) == {"Calcite"}
        assert all(value == float(f"{value:.6g}") for value in final["aqueous_total"].values())
        # Explicit close is exercised through the real transport too. Leave a
        # second session open to exercise EOF/lifespan cleanup below.
        closed = await client.call_tool("close", {"session_id": session_id})
        assert not closed.is_error, closed
        leftover = payload(await client.call_tool("setup", arguments))
    runs = tmp_path / "runs"
    run_dir = runs / session_id
    saved = json.loads((run_dir / "simulation_results.json").read_text())
    assert saved["status"] == "closed"
    # Artifacts keep the raw, full-precision engine snapshot
    assert (saved["final"]["time"], saved["final"]["total_steps"]) == (5, 3)
    assert len(saved["history"]) == 3
    operations = [json.loads(row) for row in (run_dir / "operations.jsonl").read_text().splitlines()]
    assert operations[-1] == {"operation": "react", "dt": 3.0, "max_steps": 1}
    leftover_dir = runs / leftover["session_id"]
    assert json.loads((leftover_dir / "simulation_results.json").read_text())["status"] == "closed"
    assert (run_dir / "engine_output.log").is_file()


@pytest.mark.parametrize("engine, case, temperature_dependent", [
    (PFLOTRAN, CALCITE_VF, False),  # isothermal unless the input has NONISOTHERMAL
    # RunIsothermal is read only from the TEMPERATURE block; this input sets it in RUNTIME
    (CRUNCHFLOW, CALCITE_SHORT, True),
])
async def test_stdio_native_reports_false_functionality_flags(
    repository_root, engine_process_executable, tmp_path, engine, case, temperature_dependent
):
    """State shows only the engine functionality flags that are false.

    Setup warns when a setting the client changed is one the engine ignores.
    """
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    request = {"temperature": 15.0, "aqueous_pressure": 2e5}
    async with Client(parameters, read_timeout_seconds=30) as client:
        setup = payload(await client.call_tool(
            "setup", {"case": case, "engine": engine, "request": request}
            )
        )
        reacted = payload(await client.call_tool(
            "react", {"session_id": setup["session_id"], "time_config": {"max_steps": 1}}
            )
        )
        await client.call_tool("close", {"session_id": setup["session_id"]})
    for state in (setup["state"], reacted["state"]):
        assert state["pressure_dependent"] is False
        assert state["porosity_update"] is False
        assert ("temperature_dependent" in state) is not temperature_dependent
        assert state.get("temperature_dependent", True) is temperature_dependent
    warnings = " ".join(setup["warnings"])
    assert "pressure_dependent false" in warnings
    assert ("temperature_dependent false" in warnings) is not temperature_dependent


async def test_stdio_native_chemistry_compared_across_sessions(
    repository_root,engine_process_executable, tmp_path
):
    """One session per engine, same request: both engines agree on the changed initial state."""
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    initial = {}
    async with Client(parameters, read_timeout_seconds=30) as client:
        for engine in (PFLOTRAN, CRUNCHFLOW):
            for request in ({}, {"chemistry": {"aqueous": {"Ca++": 1e-3}}}):
                setup = payload(await client.call_tool(
                    "setup", {"case": CALCITE_SHORT, "engine": engine, "request": request}
                ))
                session_id = setup["session_id"]
                initial[engine, bool(request)] = setup["state"]["aqueous_total"]["Ca++"]
                reacted = await client.call_tool(
                    "react", {"session_id": session_id, "time_config": {"max_steps": 2}}
                )
                assert not reacted.is_error, reacted
                closed = await client.call_tool("close", {"session_id": session_id})
                assert not closed.is_error, closed
    for engine in (PFLOTRAN, CRUNCHFLOW):
        # Requests and results share mol/L water, so the requested value comes back.
        # CrunchFlow converts its mol/kg input back to mol/L with its own 25 degC
        # water density (~997.07 kg/m^3) rather than setup's density, a 1e-4 offset.
        # TODO: 
        # Known issue when initialized in CrunchFlow (Just like the temperature issue)
        assert initial[engine, False] == pytest.approx(1e-5, rel=1e-2)
        assert initial[engine, True] == pytest.approx(1e-3, rel=2e-4), engine


async def test_stdio_native_auxiliary_output_follows_the_null_rule(
    repository_root, engine_process_executable, tmp_path
):
    """Both engines agree on saturation index and mineral rate on common scales.

    Unavailable fields are null with a reason, never 0.
    """
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    states, speciation = {}, {}
    async with Client(parameters, read_timeout_seconds=30) as client:
        for engine in (PFLOTRAN, CRUNCHFLOW):
            setup = payload(await client.call_tool(
                "setup", {"case": CALCITE_VF, "engine": engine}
                )
            )
            session_id = setup["session_id"]
            reacted = payload(await client.call_tool(
                "react", {"session_id": session_id, "time_config": {"max_steps": 1}}
                )
            )
            states[engine] = reacted["state"]
            speciation[engine] = payload(await client.call_tool(
                "get_speciation", {"session_id": session_id}
                )
            )
            await client.call_tool("close", {"session_id": session_id})
        exchange = payload(await client.call_tool(
            "setup", {"case": ION_EXCHANGE_VALOCCHI, "engine": PFLOTRAN}
            )
        )
        await client.call_tool("close", {"session_id": exchange["session_id"]})
        kinetic = payload(await client.call_tool(
            "setup", {"case": GENERAL_REACTION, "engine": PFLOTRAN}
            )
        )
        await client.call_tool("close", {"session_id": kinetic["session_id"]})
        gas = payload(await client.call_tool(
            "setup", {"case": CALCITE_CO2, "engine": CRUNCHFLOW}
            )
        )
        await client.call_tool("close", {"session_id": gas["session_id"]})

    pflotran, crunchflow = states[PFLOTRAN], states[CRUNCHFLOW]
    # Undersaturated calcite dissolving: log10(Q/K) about -6.4, rate about -1e-7 mol/s/m^3
    for state in (pflotran, crunchflow):
        assert state["mineral_saturation_index"]["Calcite"] == pytest.approx(-6.41, abs=0.05)
        assert state["mineral_rate"]["Calcite"] == pytest.approx(-1e-7, rel=1e-3)
        assert "unavailable" not in state
    gamma = {engine: speciation[engine]["activity_coefficient"]["H+"] for engine in speciation}
    assert gamma[PFLOTRAN] == pytest.approx(gamma[CRUNCHFLOW], rel=1e-3)
    assert set(speciation[CRUNCHFLOW]["free_ion_concentration"]) == {"H+", "HCO3-", "Ca++"}
    # No H+: pH is null with a reason
    assert exchange["state"]["pH"] is None
    assert "pH" in exchange["state"]["unavailable"]
    # PFLOTRAN names its aqueous kinetics but does not fill their rates
    assert kinetic["state"]["aqueous_kinetic_rate"] is None
    assert "aqueous_kinetic_rate" in kinetic["state"]["unavailable"]
    # CrunchFlow fills gas partial pressures
    assert set(gas["state"]["gas_partial_pressure"]) == {"CO2(g)"}


async def test_stdio_native_pflotran_freezes_a_negative_h_total(
    repository_root, engine_process_executable, tmp_path
):
    """calcite-short's negative H+ total is valid chemistry.

    CrunchFlow updates it as calcite dissolves; PFLOTRAN restores it every step and the
    response warns.
    """
    parameters = server_parameters(repository_root, engine_process_executable, tmp_path)
    totals, warnings = {}, {}
    async with Client(parameters, read_timeout_seconds=30) as client:
        for engine in (PFLOTRAN, CRUNCHFLOW):
            setup = payload(await client.call_tool(
                "setup", {"case": CALCITE_SHORT, "engine": engine}
                )
            )
            session_id = setup["session_id"]
            totals[engine], warnings[engine] = [], []
            for _ in range(3):
                reacted = payload(await client.call_tool(
                    "react", {
                            "session_id": session_id,
                            "time_config": {"dt": 1.0, "max_steps": 1}
                        }
                    )
                )
                totals[engine].append(reacted["state"]["aqueous_total"])
                warnings[engine] += reacted.get("warnings", [])
            await client.call_tool("close", {"session_id": session_id})
    pflotran, crunchflow = totals[PFLOTRAN], totals[CRUNCHFLOW]
    assert all(row["H+"] < 0 for row in pflotran + crunchflow)
    assert len({row["H+"] for row in pflotran}) == 1
    assert pflotran[-1]["Ca++"] > pflotran[0]["Ca++"]
    assert crunchflow[-1]["H+"] != crunchflow[0]["H+"]
    assert len(warnings[PFLOTRAN]) == 3
    assert all("does not update aqueous_total.H+" in text for text in warnings[PFLOTRAN])
    assert warnings[CRUNCHFLOW] == []
