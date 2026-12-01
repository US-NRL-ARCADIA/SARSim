from __future__ import annotations

import argparse
import errno
import socket

import uvicorn

from src.api.state import PIER_SCENARIO, load_engine_from_scenario_file

HOST = "127.0.0.1"


def _listen(port: int) -> socket.socket:
    try:
        return socket.create_server((HOST, port))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE or port == 0:
            raise
    # Have the OS allocate a free port and keep it reserved for Uvicorn.
    return socket.create_server((HOST, 0))


def main() -> None:
    """Start the SARSim API and integrated browser workspace."""
    parser = argparse.ArgumentParser(description="Start SARSim Studio.")
    parser.add_argument(
        "--port", type=int, default=8000,
        help="preferred local port (default: 8000; 0 selects a free port)",
    )
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    load_engine_from_scenario_file(PIER_SCENARIO)
    with _listen(args.port) as listener:
        port = listener.getsockname()[1]
        if args.port and args.port != port:
            print(f"Port {args.port} is in use; using {port} instead.")
        url = f"http://{HOST}:{port}"
        print(f"SARSim Studio: {url}", flush=True)
        print(f"API documentation: {url}/docs", flush=True)
        server = uvicorn.Server(uvicorn.Config("src.api.server:app", host=HOST, port=port))
        try:
            server.run(sockets=[listener])
        except KeyboardInterrupt:
            pass
