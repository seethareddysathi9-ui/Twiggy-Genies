import sys
sys.path.insert(0, '.')
from mcp.server.mcpserver import MCPServer
from mcp.server.context import Context

s = MCPServer("test")

@s.tool(name="test_ctx", description="test")
async def test_with_ctx(ctx: Context, x: int) -> dict:
    return {"x": x}

@s.tool(name="test_no_ctx", description="test")
async def test_no_ctx(x: int) -> dict:
    return {"x": x}

print("Tools registered:", [t for t in dir(s) if 'tool' in t.lower()])
# Try to get the starlette app
app = s.streamable_http_app(streamable_http_path="/mcp")
print("Starlette app created:", app)
