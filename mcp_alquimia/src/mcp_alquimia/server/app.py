"""Serve the supported Alquimia benchmarks as stateful MCP tools over stdio or HTTP."""

import argparse
import sys
from asyncio import CancelledError
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import uvicorn
from mcp.server.mcpserver import MCPServer

from ..manuals.search import ManualIndex
from ..simulation.sessions import SessionManager
from ..utils.paths import find_repository
from .manual_tools import register_manual_tools
from .protocol import prepare_tool_schemas
from .simulation_tools import register_simulation_tools

# Loaded by clients on every turn: when to use the server and the call order only;
# each tool's own description carries its arguments and return fields.
SERVER_INSTRUCTIONS = (
    "Geochemical batch-reaction simulator (PFLOTRAN and CrunchFlow through Alquimia). "
    "Use it instead of estimating from memory when asked how a water-mineral-gas system "
    "evolves over time: concentrations, pH, mineral amounts, or the effect of temperature, "
    "porosity, saturation, chemistry or time step. Cases cover calcite "
    "dissolution/precipitation (incl. CO2), CH4-O2 oxidation, aqueous kinetics, ion "
    "exchange, sorption isotherms, surface complexation and microbial reactions. "
    "Call order: list_cases, or search_database then assemble for a custom system; "
    "get_chemistry (before changing chemistry; values must respect its limits), setup (returns "
    "the initial state), react (repeat to continue), get_speciation (optional, free ions), "
    "close. "
    "A null state field is not available; state.unavailable gives the reason. "
    "A session runs one engine; to compare "
    "engines, run one session per engine with the same request and time_config. "
    "Look up PFLOTRAN or CrunchFlow manual details with search_docs and read_doc instead of "
    "recalling them. A state field such as temperature_dependent: false means the engine "
    "declares it ignores that setting. The Alquimia docs (collection alquimia) explain these "
    "flags and list the interface's known issues; check them when a result looks wrong."
)


def create_server(manager: SessionManager, manual_index: Path | None = None) -> MCPServer:
    """Create an MCP server that owns and cleans up the supplied session manager.

    Args:
        manager: Runtime configuration and native process owner for this server.
        manual_index: Index read by search_docs and read_doc (default:
            REPOSITORY/build/mcp_alquimia/manual_index.sqlite).

    Returns:
        A transport-agnostic server; no engines start until the setup tool is called.
    """
    manuals = ManualIndex(
        manual_index or manager.repository / "build/mcp_alquimia/manual_index.sqlite"
    )

    @asynccontextmanager
    async def lifespan(_server):
        """Reap all native sessions when the MCP connection finishes."""
        try:
            yield
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(manager.close_all)

    server = MCPServer(
        "Alquimia",
        version="0.1.0",
        lifespan=lifespan,
        instructions=SERVER_INSTRUCTIONS
    )
    register_simulation_tools(server, manager)
    register_manual_tools(server, manuals)
    prepare_tool_schemas(server)
    return server


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


async def serve(server: MCPServer, transport: str, host: str, port: int) -> None:
    """Serve one MCP server over stdio or streamable HTTP.

    Args:
        server: Server from create_server.
        transport: "stdio" or "http".
        host: HTTP bind address.
        port: HTTP port; the endpoint is http://HOST:PORT/mcp.
    """
    if transport == "stdio":
        await server.run_stdio_async()
        return

    if host not in _LOOPBACK_HOSTS:
        print(
            f"warning: the MCP HTTP endpoint on {host}:{port} has no authentication",
            file=sys.stderr
        )
    http_server = uvicorn.Server(
        uvicorn.Config(
            server.streamable_http_app(host=host),
            host=host,
            port=port,
        )
    )
    await http_server.serve()


def main() -> None:
    """Run the local MCP server using an explicitly precompiled runtime."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository",
        type=Path,
        help="Alquimia checkout (default: found above this package, then the working directory)"
    )
    parser.add_argument(
        "--executable",
        type=Path,
        help="Precompiled engine process (default: REPOSITORY/build/mcp_alquimia/bin/alquimia_engine_process)"
    )
    parser.add_argument(
        "--run-root",
        type=Path,
        help="Session artifacts (default: ~/.alquimia/runs)"
    )
    parser.add_argument(
        "--manual-index",
        type=Path,
        help="Manual search index (default: REPOSITORY/build/mcp_alquimia/manual_index.sqlite)"
    )
    parser.add_argument(
        "--timeout",
        type=float, default=60.0,
        help="Maximum seconds per native response"
    )
    parser.add_argument(
        "--max-sessions",
        type=int,
        default=4,
        help="Maximum simultaneously open sessions, each with one engine process"
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="stdio for local clients, or http (streamable HTTP at /mcp) for demos"
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP bind address (the endpoint has no authentication)"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="HTTP port"
    )
    args = parser.parse_args()
    try:
        repository = (args.repository or find_repository(Path(__file__), Path.cwd())).resolve()
    except FileNotFoundError as error:
        parser.error(str(error))
    try:
        manager = SessionManager(
            repository,
            args.executable or repository / "build/mcp_alquimia/bin/alquimia_engine_process",
            args.run_root or Path.home() / ".alquimia/runs",
            args.timeout,
            args.max_sessions,
        )
    except ValueError as error:
        parser.error(str(error))
    server = create_server(manager, args.manual_index)
    try:
        anyio.run(serve, server, args.transport, args.host, args.port)
    except (KeyboardInterrupt, CancelledError):
        # uvicorn re-raises SIGINT after its graceful shutdown; sessions are closed by then.
        pass


if __name__ == "__main__":
    main()
