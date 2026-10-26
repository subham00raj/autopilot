"""Launch the local web application: python -m autopilot.server."""

import os
import socket
from pathlib import Path

import uvicorn

from autopilot.server.app import create_app
from autopilot.settings import load_config


def main() -> None:
    port = int(os.environ.get("AUTOPILOT_PORT", "8765"))
    if not 1024 <= port <= 65535:
        raise ValueError("AUTOPILOT_PORT must be between 1024 and 65535")
    workspace = os.environ.get("AUTOPILOT_WORKSPACE")
    app = create_app(load_config(Path(workspace) if workspace else None))
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        for candidate in range(port, min(port + 20, 65536)):
            try:
                sock.bind(("127.0.0.1", candidate))
                break
            except OSError:
                continue
        else:
            raise OSError("No available local port in the requested range")
        actual_port = sock.getsockname()[1]
        print(f"Autopilot: http://127.0.0.1:{actual_port}/#token={app.state.token}", flush=True)
        uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=actual_port, access_log=False)
        ).run(sockets=[sock])
    finally:
        sock.close()


if __name__ == "__main__":
    main()
