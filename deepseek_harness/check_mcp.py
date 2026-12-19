"""MCP discovery over a real stdio connection. No paper or credential is read."""

import asyncio
import sys
import os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test():
    proc = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-m", "paper_fetcher.mcp_server"],
        env={
            k: os.environ[k]
            for k in ("PAPER_FETCHER_HOME", "PAPER_FETCHER_DSH",
                      "PAPER_FETCHER_CODEX", "PAPER_FETCHER_OPEN_ACCESS_ONLY")
            if k in os.environ
        },
    )
    async with stdio_client(proc) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            info = await client.initialize()
            tools = {
                tool.name: tool.inputSchema
                for tool in (await client.list_tools()).tools
            }
            for key, arg in (
                ("search_papers", "query"),
                ("get_paper_metadata", "doi"),
                ("fetch_paper", "identifier"),
            ):
                if arg not in tools.get(key, {}).get("required", []):
                    raise RuntimeError(f"Invalid tool signature: {key}({arg})")
            print(
                info.serverInfo.name,
                info.protocolVersion,
                "OK",
                ", ".join(sorted(tools)),
            )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(test(), timeout=60))
