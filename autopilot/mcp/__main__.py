"""Smoke-test MCP servers from a config file.

    python -m autopilot.mcp mcp.json                     # connect, list tools
    python -m autopilot.mcp mcp.json --call NAME '{...}'  # also call one tool
"""

from __future__ import annotations

import argparse
import asyncio
import json

from autopilot.mcp.manager import MCPManager
from autopilot.tools.registry import ToolRegistry


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("config", help="path to an mcpServers JSON file")
    parser.add_argument("--call", metavar="TOOL", help="registered tool name to call")
    parser.add_argument("args", nargs="?", default="{}", help="JSON arguments for --call")
    options = parser.parse_args()

    registry = ToolRegistry(isolated=True)
    async with MCPManager.from_file(options.config, registry) as mcp:
        for status in mcp.status.values():
            state = f"{len(status.tools)} tools" if status.connected else f"FAILED: {status.error}"
            print(f"{status.name} ({status.server_name or '?'}): {state}")
            for name in status.tools:
                meta = registry.get(name)._tool_meta  # type: ignore[attr-defined]
                flag = "read-only" if meta["is_read_only"] else "needs approval"
                print(f"  - {name} [{flag}]")

        if options.call:
            output = await registry.aexecute(options.call, json.loads(options.args))
            print(f"\n{options.call} ->\n{output}")
        return 0 if all(s.connected for s in mcp.status.values()) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
