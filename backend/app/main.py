"""
main.py — FastAPI application entry point for Twiggy Genie backend.

Run with:
    uvicorn app.main:app --reload

MCP endpoint: /mcp  (Streamable HTTP, Streamable HTTP transport)
REST docs:    /docs
Health:       /health

Architecture note — MCP lifecycle:
  The MCP StreamableHTTPSessionManager requires its run() async context
  manager to be active before it can handle any requests. We start it
  inside a FastAPI lifespan and route /mcp requests to its handle_request
  method via a thin ASGI middleware, keeping all FastAPI routes intact.
"""

import contextlib
from typing import Callable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import auth, cart, orders, profile, restaurants, agent_router
from app.mcp_server import mcp_server

# ---------------------------------------------------------------------------
# Build the MCP Starlette app to trigger session_manager creation.
# host="0.0.0.0" disables DNS-rebinding protection for remote access.
# ---------------------------------------------------------------------------
_mcp_starlette = mcp_server.streamable_http_app(
    streamable_http_path="/mcp",
    host="0.0.0.0",
)
_session_manager = mcp_server._lowlevel_server._session_manager


# ---------------------------------------------------------------------------
# FastAPI lifespan — runs the session_manager task group for the app lifetime
# ---------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    async with _session_manager.run():
        yield


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Twiggy Genie API",
    description="AI-powered food ordering backend — Twiggy Commerce API",
    version="1.0.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Commerce API routers
# ---------------------------------------------------------------------------
app.include_router(auth.router,        tags=["Authentication"])
app.include_router(profile.router,     tags=["Profile"])
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(agent_router.router)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "mcp_endpoint": "/mcp"}


# ---------------------------------------------------------------------------
# MCP ASGI middleware — intercepts /mcp requests AFTER the lifespan starts,
# forwards them to the session manager, lets everything else through to FastAPI.
#
# This is added LAST (outermost wrapper) so FastAPI routes take priority
# for all non-/mcp paths.
# ---------------------------------------------------------------------------
class MCPMiddleware:
    """
    Thin ASGI wrapper: routes /mcp* to the MCP session manager,
    passes all other paths to the inner FastAPI app.
    """
    def __init__(self, inner_app):
        self._inner = inner_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "")
            if path == "/mcp" or path.startswith("/mcp/"):
                await _session_manager.handle_request(scope, receive, send)
                return
        await self._inner(scope, receive, send)


# Wrap the FastAPI app with the MCP middleware
app = MCPMiddleware(app)
