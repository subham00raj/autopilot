"""Run the chatbot HTTP API (uvicorn). The web UI in client/ talks to it.

    python -m autopilot.chatbot serve [--host HOST] [--port PORT]
"""

from __future__ import annotations

import argparse
import os
import sys


def serve(host: str, port: int) -> None:
    import uvicorn

    from autopilot.chatbot.api import create_app

    uvicorn.run(create_app(), host=host, port=port, proxy_headers=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    serve_parser = sub.add_parser("serve", help="run the HTTP API")
    serve_parser.add_argument("--host", default=os.getenv("AUTOPILOT_HOST", "127.0.0.1"))
    serve_parser.add_argument("--port", type=int, default=int(os.getenv("AUTOPILOT_PORT", "8000")))
    options = parser.parse_args()

    serve(options.host, options.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
