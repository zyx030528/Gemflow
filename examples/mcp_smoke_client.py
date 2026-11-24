#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP smoke client: list tools, get environment, list runs.

Requires `mcp` (pip install -e '.[mcp]'). Runs the server in-process over
stdio, so no client config is needed:

    python examples/mcp_smoke_client.py
"""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

RUNS = os.environ.get("GEMFLOW_RUNS", os.path.join(os.path.expanduser("~"),
                                                   "gemflow-runs"))
DATA = os.environ.get("GEMFLOW_DATA", os.path.join(os.path.expanduser("~"),
                                                   "gemflow-data"))


async def main() -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "gemflow_mcp_cli", "--transport", "stdio",
              "--runs-root", RUNS, "--data-root", DATA],
        env={**os.environ, "GEMFLOW_RUNS": RUNS, "GEMFLOW_DATA": DATA},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("tools:", len(tools.tools))
            print("  " + ", ".join(sorted(t.name for t in tools.tools)))

            env = await session.call_tool("gemflow_get_environment", {})
            print("environment:", env.content[0].text)

            runs = await session.call_tool("gemflow_list_runs", {})
            if runs.is_error:
                print("list_runs error:", runs)
            else:
                print("runs:", json.dumps(json.loads(runs.content[0].text),
                                          ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
