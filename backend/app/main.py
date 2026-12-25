
"""
main.py — FastAPI application entry point for Twiggy Genie.

Run with:
    uvicorn app.main:app --reload

MCP endpoint: /mcp
REST docs:    /docs
Health:       /health
"""

import contextlib

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import auth, cart, orders, profile, restaurants, agent_router
from app.mcp_server import mcp_server
from app.db import Base, engine

# ---------------------------------------------------------------------------
# MCP application and session manager
# ---------------------------------------------------------------------------

_mcp_starlette = mcp_server.streamable_http_app(
    streamable_http_path="/mcp",
    host="0.0.0.0",
)

_session_manager = mcp_server._lowlevel_server._session_manager


# ---------------------------------------------------------------------------
# Database initialization and MCP lifespan
# ---------------------------------------------------------------------------

@contextlib.asynccontextmanager
async def lifespan(fastapi_app: FastAPI):

    # Import models to register all SQLAlchemy tables.
    from app import models

    # Create missing database tables.
    # Existing tables and their data are preserved.
    Base.metadata.create_all(bind=engine)

    print("[db] Database tables initialized successfully.")

    # Start MCP session manager.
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

app.include_router(auth.router, tags=["Authentication"])
app.include_router(profile.router, tags=["Profile"])
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(agent_router.router)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health", tags=["Health"])
def health():
    return {
        "status": "ok",
        "mcp_endpoint": "/mcp",
    }


# ---------------------------------------------------------------------------
# MCP ASGI middleware
# ---------------------------------------------------------------------------

class MCPMiddleware:
    """
    Routes MCP requests to the MCP session manager.
    All other requests go to FastAPI.
    """

    def __init__(self, inner_app):
        self._inner = inner_app

    async def __call__(self, scope, receive, send):

        if scope.get("type") in ("http", "websocket"):

            path = scope.get("path", "")

            if path == "/mcp" or path.startswith("/mcp/"):

                await _session_manager.handle_request(
                    scope,
                    receive,
                    send,
                )

                return

        await self._inner(scope, receive, send)


# ---------------------------------------------------------------------------
# Wrap FastAPI application
# ---------------------------------------------------------------------------

app = MCPMiddleware(app)
