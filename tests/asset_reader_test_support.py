"""Exercise preserved internal asset readers without publishing an MCP tool."""
from mcp.server.fastmcp.tools.base import Tool


async def preserved_asset_tool(server):
    assert 'asset_twits'not in {t.name for t in await server.mcp.list_tools()}
    tool=Tool.from_function(server.asset_twits)
    class InternalReader:
        inputSchema=tool.parameters
        async def call_tool(self,name,arguments):
            assert name=='asset_twits'
            return await tool.run(arguments,convert_result=True)
    return InternalReader()
