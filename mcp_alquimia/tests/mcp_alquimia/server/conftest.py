"""Fixtures shared by the MCP server tests."""

from pathlib import Path
import sys

import pytest

from mcp_alquimia.assembly.system_registry import SystemStore
from mcp_alquimia.simulation.sessions import SessionManager

from fake_engine_process import FakeEngineProcess
from mcp_tool_result import payload


@pytest.fixture
def call():
    """Return a tool caller that requires one compact JSON text result and parses it."""
    async def call_tool(client, name, **arguments):
        return payload(await client.call_tool(name, arguments))
    return call_tool


@pytest.fixture
def manager(monkeypatch, repository_root, tmp_path):
    """Provide an isolated session owner using fake native processes.

    Assembled systems are written under tmp_path, not the repository's build directory.
    """
    monkeypatch.setattr("mcp_alquimia.simulation.sessions.AlquimiaEngineProcess", FakeEngineProcess)
    monkeypatch.setattr(FakeEngineProcess, "instances", [])
    monkeypatch.setattr(FakeEngineProcess, "fail_operation", None)
    manager = SessionManager(
        repository_root,
        Path(sys.executable),
        tmp_path / "runs",
        max_sessions=2
        )
    manager.systems = SystemStore(tmp_path / "assembled")
    return manager
