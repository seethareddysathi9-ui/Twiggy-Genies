
"""
test_phase5.py — MCP server tests for Phase 5.

Tests:
1. REST API remains available after MCP mount.
2. MCP endpoint responds correctly.
3. MCP initialize handshake works.
4. All 8 required tools are discoverable.
5. Anonymous restaurant and menu tools work.
6. Auth-required tools reject missing/invalid tokens.
7. Authenticated cart and order tools work.
8. User isolation is enforced.
9. Orders can be cancelled.

Order flow:
add_to_cart -> preview_order -> place_order using confirmation_id.

Uses FastAPI TestClient and the real configured database.
"""

import os
import sys
import json
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient
from app.main import app


# ---------------------------------------------------------------------------
# Test setup
# ---------------------------------------------------------------------------

_client_ctx = TestClient(app, raise_server_exceptions=False)
_client_ctx.__enter__()
client = _client_ctx

results = []


def check(label, condition, detail=""):
    passed = bool(condition)
    status = "[PASS]" if passed else "[FAIL]"
    msg = f"  {status}  {label}"

    if detail:
        msg += f" -- {detail}"

    print(msg)
    results.append((label, passed))
    return passed


def section(title):
    print(f"\n{'=' * 55}\n  {title}\n{'=' * 55}")


def safe_json(response):
    try:
        return response.json()
    except Exception:
        return {}


def eval_token(diet="nonveg", city="Bengaluru"):
    response = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": [],
            "city": city,
            "budget": 0,
        },
    )

    return safe_json(response).get("token", "")


# ---------------------------------------------------------------------------
# MCP JSON-RPC helpers
# ---------------------------------------------------------------------------

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def mcp_post(payload: dict, session_id: str | None = None):
    headers = dict(MCP_HEADERS)

    if session_id:
        headers["mcp-session-id"] = session_id

    response = client.post(
        "/mcp",
        content=json.dumps(payload),
        headers=headers,
    )

    content_type = response.headers.get("content-type", "")

    if "json" in content_type:
        try:
            return response.status_code, response.json()
        except Exception:
            return response.status_code, response.text

    return response.status_code, response.text


def mcp_initialize():
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {
                "name": "test-client",
                "version": "1.0",
            },
        },
    }

    headers = dict(MCP_HEADERS)

    response = client.post(
        "/mcp",
        content=json.dumps(payload),
        headers=headers,
    )

    session_id = response.headers.get("mcp-session-id")
    content_type = response.headers.get("content-type", "")

    if "json" in content_type:
        try:
            body = response.json()
        except Exception:
            body = None
    else:
        body = None

        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    body = json.loads(line[5:].strip())
                except Exception:
                    pass
                break

    return session_id, body


def mcp_list_tools(session_id: str):
    notification = {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "params": {},
    }

    mcp_post(notification, session_id)

    payload = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    }

    status, body = mcp_post(payload, session_id)

    if isinstance(body, dict):
        tools = body.get("result", {}).get("tools", [])
        return [tool["name"] for tool in tools]

    if isinstance(body, str):
        for line in body.splitlines():
            if line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                    tools = data.get("result", {}).get("tools", [])
                    return [tool["name"] for tool in tools]
                except Exception:
                    pass

    return []


def mcp_call_tool(session_id: str, tool_name: str, arguments: dict):
    payload = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments,
        },
    }

    status, body = mcp_post(payload, session_id)

    if isinstance(body, dict):
        result = body.get("result", {})
        content = result.get("content", [])

        if content and isinstance(content, list):
            text = content[0].get("text", "{}")

            try:
                return json.loads(text)
            except Exception:
                return {"raw": text}

        return result

    if isinstance(body, str):
        for line in body.splitlines():
            if line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                    result = data.get("result", {})
                    content = result.get("content", [])

                    if content:
                        text = content[0].get("text", "{}")

                        try:
                            return json.loads(text)
                        except Exception:
                            return {"raw": text}

                    return result

                except Exception:
                    pass

    return {"error": f"unexpected response: {body}"}


# ---------------------------------------------------------------------------
# Safe order helper
# ---------------------------------------------------------------------------

def preview_and_place_order(session_id, bearer, delivery_address=None):
    """
    Preview the cart and place the order using its confirmation ID.

    Does not bypass confirmation safeguards.
    """

    preview = mcp_call_tool(
        session_id,
        "preview_order",
        {"authorization": bearer},
    )

    confirmation_id = preview.get("confirmation_id")

    if not confirmation_id:
        return {
            "error": "Preview did not return a confirmation_id",
            "preview": preview,
        }

    arguments = {
        "authorization": bearer,
        "confirmation_id": confirmation_id,
    }

    if delivery_address:
        arguments["delivery_address"] = delivery_address

    return mcp_call_tool(
        session_id,
        "place_order",
        arguments,
    )


# ---------------------------------------------------------------------------
# Warm up database
# ---------------------------------------------------------------------------

print("[warmup] Pinging DB...")

for _ in range(3):
    warmup = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru"},
    )

    if warmup.status_code == 200:
        print(f"[warmup] Done ({len(warmup.json())} results).")
        break


# ---------------------------------------------------------------------------
# 1. REST API still works
# ---------------------------------------------------------------------------

section("1. REST API intact after MCP mount")

response = client.get("/health")

check("GET /health returns 200", response.status_code == 200)

check(
    "Health reports mcp_endpoint=/mcp",
    safe_json(response).get("mcp_endpoint") == "/mcp",
)

response = client.get("/docs")

check(
    "GET /docs (Swagger UI) returns 200",
    response.status_code == 200,
)

response = client.get("/api/restaurants/R001")

check(
    "GET /api/restaurants/R001 still works",
    response.status_code == 200,
)


# ---------------------------------------------------------------------------
# 2. MCP endpoint reachability
# ---------------------------------------------------------------------------

section("2. MCP endpoint reachability")

response = client.get("/mcp")

check(
    "/mcp responds (not 404 or 500)",
    response.status_code not in (404, 500),
    f"got {response.status_code}",
)

check(
    "/mcp returns JSON error for sessionless GET",
    "jsonrpc" in response.text or response.status_code in (400, 405),
    f"status={response.status_code} body={response.text[:80]}",
)


# ---------------------------------------------------------------------------
# 3. MCP initialize
# ---------------------------------------------------------------------------

section("3. MCP initialize handshake")

session_id, init_body = mcp_initialize()

check(
    "initialize returns a session_id",
    bool(session_id),
    str(session_id),
)

check(
    "initialize response is not None",
    init_body is not None,
)

if init_body and isinstance(init_body, dict):
    check(
        "initialize result has protocolVersion",
        "protocolVersion" in init_body.get("result", init_body),
        str(init_body),
    )
elif init_body:
    check("initialize result received (SSE)", True)


# ---------------------------------------------------------------------------
# 4. Tool discovery
# ---------------------------------------------------------------------------

section("4. Tool discovery (tools/list)")

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}

tool_names = []

if session_id:
    tool_names = mcp_list_tools(session_id)

check(
    "tools/list returns at least 8 tools",
    len(tool_names) >= 8,
    f"got {len(tool_names)}: {tool_names}",
)

for tool in sorted(REQUIRED_TOOLS):
    check(
        f"Tool '{tool}' is discoverable",
        tool in tool_names,
    )


# ---------------------------------------------------------------------------
# 5. Anonymous tools
# ---------------------------------------------------------------------------

section("5. Anonymous tools work")

session_id2, _ = mcp_initialize()

mcp_post(
    {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "params": {},
    },
    session_id2,
)

result = mcp_call_tool(
    session_id2,
    "search_restaurants",
    {"city": "Bengaluru"},
)

check(
    "search_restaurants returns restaurants list",
    isinstance(result.get("restaurants"), list),
    str(result)[:100],
)

check(
    "search_restaurants Bengaluru count > 0",
    len(result.get("restaurants", [])) > 0,
)

result = mcp_call_tool(
    session_id2,
    "get_menu",
    {"restaurant_id": "R001"},
)

check(
    "get_menu R001 returns dishes",
    isinstance(result.get("dishes"), list),
    str(result)[:100],
)

check(
    "get_menu R001 has 25 dishes",
    len(result.get("dishes", [])) == 25,
    str(len(result.get("dishes", []))),
)


# ---------------------------------------------------------------------------
# 6. Authentication rejection
# ---------------------------------------------------------------------------

section("6. Auth rejection on missing/invalid token")

result = mcp_call_tool(
    session_id2,
    "view_cart",
    {"authorization": ""},
)

check(
    "view_cart with empty token returns error",
    "error" in result,
    str(result)[:100],
)

result = mcp_call_tool(
    session_id2,
    "view_cart",
    {"authorization": "Bearer notavalidtoken"},
)

check(
    "view_cart with bad token returns error",
    "error" in result,
    str(result)[:100],
)

result = mcp_call_tool(
    session_id2,
    "add_to_cart",
    {
        "dish_id": "D0001",
        "quantity": 1,
        "authorization": "Bearer fake",
    },
)

check(
    "add_to_cart with bad token returns error",
    "error" in result,
    str(result)[:100],
)


# ---------------------------------------------------------------------------
# 7. Authenticated tool calls
# ---------------------------------------------------------------------------

section("7. Authenticated tool calls")

tok = eval_token(diet="nonveg", city="Bengaluru")
bearer = f"Bearer {tok}"

result = mcp_call_tool(
    session_id2,
    "view_cart",
    {"authorization": bearer},
)

check(
    "view_cart with valid token succeeds",
    "error" not in result,
    str(result)[:100],
)

check(
    "view_cart returns cart_items list",
    isinstance(result.get("cart_items"), list),
)

# Add to cart
result = mcp_call_tool(
    session_id2,
    "add_to_cart",
    {
        "dish_id": "D0001",
        "quantity": 2,
        "authorization": bearer,
    },
)

check(
    "add_to_cart D0001 qty=2 succeeds",
    "error" not in result,
    str(result)[:100],
)

check(
    "add_to_cart confirms message",
    "message" in result or "cart_items" in result,
)

# Verify cart
result = mcp_call_tool(
    session_id2,
    "view_cart",
    {"authorization": bearer},
)

check(
    "view_cart shows D0001 after add",
    any(
        item.get("dish_id") == "D0001"
        for item in result.get("cart_items", [])
    ),
)

check(
    "view_cart subtotal is 686 (343*2)",
    result.get("subtotal") == 686,
    str(result.get("subtotal")),
)

# Preview order
preview = mcp_call_tool(
    session_id2,
    "preview_order",
    {"authorization": bearer},
)

check(
    "preview_order returns total",
    preview.get("total") == 686,
    str(preview)[:100],
)

check(
    "preview_order does not place order",
    "order_id" not in preview,
)

check(
    "preview_order returns confirmation_id",
    bool(preview.get("confirmation_id")),
)

# Place order using confirmation
confirmation_id = preview.get("confirmation_id")

if confirmation_id:
    result = mcp_call_tool(
        session_id2,
        "place_order",
        {
            "authorization": bearer,
            "confirmation_id": confirmation_id,
            "delivery_address": "123 Test St",
        },
    )
else:
    result = {
        "error": "No confirmation_id returned by preview_order"
    }

check(
    "place_order succeeds",
    "error" not in result and "order_id" in result,
    str(result)[:100],
)

order_id = result.get("order_id")

check(
    "place_order status is PLACED",
    result.get("status") == "PLACED",
)

check(
    "place_order total is 686",
    result.get("total") == 686,
)

# Verify cart cleared
result = mcp_call_tool(
    session_id2,
    "view_cart",
    {"authorization": bearer},
)

check(
    "cart is empty after place_order",
    result.get("subtotal", -1) == 0,
)

# Track order
if order_id:
    result = mcp_call_tool(
        session_id2,
        "track_order",
        {
            "order_id": order_id,
            "authorization": bearer,
        },
    )

    check(
        "track_order returns PLACED status",
        result.get("status") == "PLACED",
        str(result)[:100],
    )


# ---------------------------------------------------------------------------
# 8. User isolation
# ---------------------------------------------------------------------------

section("8. User isolation")

tok2 = eval_token(diet="veg", city="Mumbai")
bearer2 = f"Bearer {tok2}"

# User2 adds an item to their own cart
add_result2 = mcp_call_tool(
    session_id2,
    "add_to_cart",
    {
        "dish_id": "D0001",
        "quantity": 1,
        "authorization": bearer2,
    },
)

check(
    "User2 can add to their own cart",
    "error" not in add_result2,
    str(add_result2)[:100],
)

# User2 previews and places their own order
r2 = preview_and_place_order(
    session_id2,
    bearer2,
    "456 Test Ave",
)

order_id2 = r2.get("order_id")

check(
    "User2 can place their own confirmed order",
    "error" not in r2 and bool(order_id2),
    str(r2)[:100],
)

# User1 cannot track User2's order
if order_id2:
    result = mcp_call_tool(
        session_id2,
        "track_order",
        {
            "order_id": order_id2,
            "authorization": bearer,
        },
    )

    check(
        "User1 cannot track User2's order",
        "error" in result,
        str(result)[:100],
    )
else:
    check(
        "User1 cannot track User2's order",
        False,
        "User2 order was not created",
    )


# ---------------------------------------------------------------------------
# 9. Cancellation
# ---------------------------------------------------------------------------

section("9. cancel_order")

tok3 = eval_token(city="Bengaluru")
bearer3 = f"Bearer {tok3}"

# Add item to the third user's cart
add_result3 = mcp_call_tool(
    session_id2,
    "add_to_cart",
    {
        "dish_id": "D0001",
        "quantity": 1,
        "authorization": bearer3,
    },
)

check(
    "Cancellation test user can add item",
    "error" not in add_result3,
    str(add_result3)[:100],
)

# Preview and place order using confirmation
placed = preview_and_place_order(
    session_id2,
    bearer3,
)

cancel_id = placed.get("order_id")

check(
    "Cancellation test order is placed",
    "error" not in placed and bool(cancel_id),
    str(placed)[:100],
)

if cancel_id:
    result = mcp_call_tool(
        session_id2,
        "cancel_order",
        {
            "order_id": cancel_id,
            "authorization": bearer3,
        },
    )

    check(
        "cancel_order succeeds",
        result.get("status") == "CANCELLED",
        str(result)[:100],
    )

    # Cannot cancel twice
    result = mcp_call_tool(
        session_id2,
        "cancel_order",
        {
            "order_id": cancel_id,
            "authorization": bearer3,
        },
    )

    check(
        "cancel already-CANCELLED order returns error",
        "error" in result,
        str(result)[:100],
    )


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

section("Summary")

passed = sum(1 for _, ok in results if ok)
total = len(results)
failed = total - passed

print(f"\n  {passed}/{total} checks passed.  {failed} failed.\n")

if failed:
    print("  Failed checks:")

    for label, ok in results:
        if not ok:
            print(f"    [FAIL] {label}")

_client_ctx.__exit__(None, None, None)

sys.exit(0 if failed == 0 else 1)
