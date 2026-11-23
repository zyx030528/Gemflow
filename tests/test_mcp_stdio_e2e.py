"""Real stdio E2E tests for gemflow-mcp.

These need the `mcp` client package; on machines without it they skip
(installed on the server gemflow env: pip install -e '.[mcp]').
"""
import json
import os
import sys

import pytest

mcp = pytest.importorskip("mcp")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _params(tmp_path, env=None):
    base = dict(os.environ)
    base.update({
        "GEMFLOW_RUNS": str(tmp_path / "runs"),
        "GEMFLOW_DATA": str(tmp_path / "data"),
    })
    base.update(env or {})
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "gemflow_mcp_cli", "--transport", "stdio",
              "--runs-root", str(tmp_path / "runs"),
              "--data-root", str(tmp_path / "data")],
        env=base,
    )


@pytest.mark.asyncio
async def test_stdio_tool_listing(tmp_path):
    (tmp_path / "data").mkdir()
    async with stdio_client(_params(tmp_path)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            for expected in ("gemflow_run", "gemflow_revise", "gemflow_build",
                             "gemflow_all", "gemflow_get_environment",
                             "gemflow_status", "gemflow_validate"):
                assert expected in names


@pytest.mark.asyncio
async def test_stdio_envelope_success(tmp_path):
    (tmp_path / "data").mkdir()
    async with stdio_client(_params(tmp_path)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool("gemflow_get_environment", {})
            text = res.content[0].text
            payload = json.loads(text)
            assert payload["ok"] is True
            assert payload["data"]["version"]


@pytest.mark.asyncio
async def test_stdio_security_envelope(tmp_path):
    (tmp_path / "data").mkdir()
    outside = tmp_path / "outside.tsv"
    outside.write_text("x", encoding="utf-8")
    async with stdio_client(_params(tmp_path)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool(
                "gemflow_validate",
                {"run_id": "x", "kind": "auxotrophy", "dataset": str(outside)})
            text = res.content[0].text
            payload = json.loads(text)
            assert payload["ok"] is False
            assert payload["code"] == "PATH_OUTSIDE_ROOTS"
