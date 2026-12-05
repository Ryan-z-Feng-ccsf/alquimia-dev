"""Fixtures shared by the MCP server tests."""

from pathlib import Path
import sys

import pytest

from fake_engine_process import FakeEngineProcess
from mcp_alquimia.simulation.sessions import SessionManager


@pytest.fixture
def anyio_backend():
    """Use the asyncio backend supported by the project's installed MCP SDK."""
    return "asyncio"


@pytest.fixture
def manager(monkeypatch, repository_root, tmp_path):
    """Provide an isolated session owner using fake native processes."""
    monkeypatch.setattr("mcp_alquimia.simulation.sessions.AlquimiaEngineProcess", FakeEngineProcess)
    monkeypatch.setattr(FakeEngineProcess, "instances", [])
    monkeypatch.setattr(FakeEngineProcess, "fail_operation", None)
    return SessionManager(
        repository_root,
        Path(sys.executable),
        tmp_path / "runs",
        max_sessions=2
        )
