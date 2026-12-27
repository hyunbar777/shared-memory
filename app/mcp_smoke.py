import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .config import public_api_base


async def main():
    url = os.environ.get("MCP_TEST_URL") or f"{public_api_base()}/mcp/"
    token = os.environ["MCP_AUTH_TOKEN"]
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=30) as client:
        async with streamable_http_client(url, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = [tool.name for tool in tools.tools]
                for required in ("memory_search", "memory_save", "skill_backtest", "turn_receipt_list", "space_list"):
                    assert required in names, f"missing MCP tool: {required}"
                result = await session.call_tool("memory_search", {"query": "deployment smoke test", "limit": 3})
                assert not result.isError
                print({"mcp": "passed", "tool_count": len(names), "memory_search": "passed"})


if __name__ == "__main__":
    asyncio.run(main())
