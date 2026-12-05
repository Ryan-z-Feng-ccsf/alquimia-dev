"""Serve the MCP tools over streamable HTTP.

The in-process tests use fake engines and check session ownership across clients;
the command test launches the real server process, which needs no compiled engine for
discovery, and checks its lifetime and port handling.
"""

import json
import os
import signal
import socket
import subprocess
import sys

import anyio
from mcp import Client
import pytest
import uvicorn

from fake_engine_process import FakeEngineProcess
from mcp_alquimia.server.app import create_server, serve


pytestmark = pytest.mark.anyio

FAKE_SETUP = {"case": "calcite-short", "engine": "PFloTran"}


def free_port() -> int:
    """Return a loopback TCP port that is currently unused."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_is_open(port: int) -> bool:
    """Return whether something accepts connections on the loopback port."""
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


async def wait_for_port(port: int, process: subprocess.Popen | None = None) -> None:
    """Wait until the HTTP server accepts connections.

    Raises:
        AssertionError: If the server process exits first.
    """
    while not port_is_open(port):
        if process is not None:
            assert process.poll() is None, f"server exited with {process.returncode}"
        await anyio.sleep(0.05)


async def call(client, name, **arguments):
    """Call a tool and return its single JSON text result, parsed."""
    result = await client.call_tool(name, arguments)
    assert not result.is_error, result
    (text,) = (block.text for block in result.content)
    return json.loads(text)


@pytest.fixture
def http_servers(monkeypatch):
    """Record the uvicorn servers that serve() creates, so a test can stop them."""
    created = []

    class RecordingServer(uvicorn.Server):
        def __init__(self, config):
            super().__init__(config)
            created.append(self)

    monkeypatch.setattr(uvicorn, "Server", RecordingServer)
    return created


async def test_http_sessions_outlive_clients_and_close_with_server(
    manager, http_servers
):
    """An HTTP client may continue another client's session; stopping the server reaps it."""
    port = free_port()
    url = f"http://127.0.0.1:{port}/mcp"
    with anyio.fail_after(30):
        async with anyio.create_task_group() as group:
            group.start_soon(serve, create_server(manager), "http", "127.0.0.1", port)
            await wait_for_port(port)
            async with Client(url) as first:
                assert len((await first.list_tools()).tools) == 7
                session_id = (await call(first, "setup", **FAKE_SETUP))["session_id"]
            async with Client(url) as second:
                stepped = await call(
                    second,
                    "react",
                    session_id=session_id,
                    time_config={"dt": 2.0, "max_steps": 3},
                )
                assert (stepped["time"], stepped["total_steps"]) == (6, 3)
            (process,) = FakeEngineProcess.instances
            # Sessions belong to the server, not to the HTTP client that created them.
            assert not process.closed
            (server,) = http_servers
            server.should_exit = True
    assert process.closed
    assert not port_is_open(port)


@pytest.mark.parametrize("host, warned", [("127.0.0.1", False), ("0.0.0.0", True)])
async def test_non_loopback_host_warns_of_missing_authentication(
    manager, monkeypatch, capsys, host, warned
):
    """Binding beyond loopback prints a warning to stderr."""

    async def no_serve(self):
        """Skip binding: only the warning is under test."""

    monkeypatch.setattr(uvicorn.Server, "serve", no_serve)
    await serve(create_server(manager), "http", host, 8000)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert ("no authentication" in captured.err) is warned


def server_command(repository_root, tmp_path, *transport_args):
    """Return the server's command line and environment; the engine is never built."""
    command = [
        sys.executable,
        "-m",
        "mcp_alquimia.server.app",
        "--repository",
        str(repository_root),
        "--executable",
        str(tmp_path / "missing_engine_process"),
        "--run-root",
        str(tmp_path / "runs"),
        *transport_args,
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repository_root / "mcp_alquimia/src")
    return command, env


async def test_http_command_serves_and_exits_cleanly_on_interrupt(
    repository_root, tmp_path
):
    """The http command answers MCP over HTTP and exits 0 on Ctrl-C."""
    port = free_port()
    command, env = server_command(
        repository_root, tmp_path, "--transport", "http", "--port", str(port)
    )
    stdout_path, stderr_path = tmp_path / "stdout.log", tmp_path / "stderr.log"
    with open(stdout_path, "wb") as stdout, open(stderr_path, "wb") as stderr:
        process = subprocess.Popen(
            command, env=env, cwd=tmp_path, stdout=stdout, stderr=stderr
        )
    try:
        with anyio.fail_after(60):
            await wait_for_port(port, process)
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                assert "calcite-short" in (await call(client, "list_cases"))["cases"]
                error = await client.call_tool("setup", FAKE_SETUP)
                assert error.is_error and "Build it explicitly" in error.content[0].text
        process.send_signal(signal.SIGINT)
        assert process.wait(timeout=30) == 0, stderr_path.read_text()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    assert not port_is_open(port)
