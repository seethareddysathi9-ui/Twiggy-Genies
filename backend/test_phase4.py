
"""
test_phase4.py — Focused tests for Phase 4: Commerce API.

Runs against the real Neon PostgreSQL database via FastAPI TestClient.
Uses /api/eval/token to create isolated test users each run.
No credentials are printed.

Usage (from backend/ with venv active):
    python test_phase4.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app, raise_server_exceptions=False)

results = []


def check(label, condition, detail=""):
    s = "[PASS]" if condition else "[FAIL]"
    msg = f"  {s}  {label}"
    if detail:
        msg += f" -- {detail}"
    print(msg)
    results.append((label, condition))
    return condition


def section(title):
    print(f"\n{'='*55}\n  {title}\n{'='*55}")


def safe_json(r):
    try:
        return r.json()
    except Exception:
        return {}


def eval_token(diet="nonveg", allergens=None, city="Bengaluru", budget=0):
    r = client.post("/api/eval/token", json={
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
        "budget": budget
    })
    return safe_json(r).get("token", "")


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create_order_with_confirmation(token, delivery_address=None):
    """
    Use the current two-step order flow:
    1. Preview the cart.
    2. Use the returned confirmation_id to place the order.
    """
    headers = auth(token)

    preview = client.post("/api/orders/preview", headers=headers)

    if preview.status_code != 200:
        return preview

    preview_data = safe_json(preview)
    confirmation_id = preview_data.get("confirmation_id")

    if not confirmation_id:
        return preview

    payload = {
        "confirmation_id": confirmation_id
    }

    if delivery_address:
        payload["delivery_address"] = delivery_address

    return client.post(
        "/api/orders",
        json=payload,
        headers=headers
    )


# Warm up the DB connection before tests
print("[warmup] Pinging database via restaurant list...")

for _attempt in range(3):
    _w = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru"}
    )

    if _w.status_code == 200:
        print(f"[warmup] Done ({len(_w.json())} Bengaluru restaurants).")
        break

    print(
        f"[warmup] Attempt {_attempt+1} failed "
        f"(status {_w.status_code}), retrying..."
    )
else:
    print("[warmup] WARNING: Could not reach /api/restaurants")


# ---------------------------------------------------------------------------
# 1. Restaurant search
# ---------------------------------------------------------------------------

section("1. Restaurant search")

r = client.get("/api/restaurants")
check("GET /api/restaurants returns 200", r.status_code == 200)

all_rests = safe_json(r)
check("Returns 120 restaurants", len(all_rests) == 120, str(len(all_rests)))

r = client.get(
    "/api/restaurants",
    params={"city": "Bengaluru"}
)
check("Filter by city=Bengaluru returns subset", r.status_code == 200)

cities = {x["city"] for x in r.json()}
check("All results are in Bengaluru", cities == {"Bengaluru"}, str(cities))

r = client.get(
    "/api/restaurants",
    params={"cuisine": "Biryani"}
)
check("Filter by cuisine=Biryani", r.status_code == 200)

cuisines = {x["cuisine"] for x in r.json()}
check("All results are Biryani cuisine", cuisines == {"Biryani"}, str(cuisines))

r = client.get(
    "/api/restaurants",
    params={"min_rating": 4.5}
)
check("Filter by min_rating=4.5", r.status_code == 200)

ratings = [x["rating"] for x in r.json()]
check(
    "All results have rating >= 4.5",
    all(rv >= 4.5 for rv in ratings),
    str(min(ratings) if ratings else "empty")
)

r = client.get(
    "/api/restaurants",
    params={"max_price_band": 2}
)
check("Filter by max_price_band=2", r.status_code == 200)

bands = [x["price_band"] for x in r.json()]
check(
    "All results have price_band <= 2",
    all(b <= 2 for b in bands)
)

r = client.get(
    "/api/restaurants",
    params={"veg_only": True}
)
check(
    "Filter veg_only returns results",
    r.status_code == 200 and len(r.json()) > 0
)

r = client.get(
    "/api/restaurants",
    params={
        "city": "Bengaluru",
        "user_lat": 12.9716,
        "user_lng": 77.5946
    }
)
check("ETA computed when user coords provided", r.status_code == 200)

etas = [
    x["eta_minutes"]
    for x in r.json()
    if x["eta_minutes"] is not None
]

check(
    "ETA values are positive integers",
    all(e > 0 for e in etas),
    f"sample: {etas[:3]}"
)


# ---------------------------------------------------------------------------
# 2. Single restaurant + menu
# ---------------------------------------------------------------------------

section("2. Restaurant detail and menu")

r = client.get("/api/restaurants/R001")
check("GET /api/restaurants/R001 returns 200", r.status_code == 200)

rest = safe_json(r)

check("R001 city is Bengaluru", rest.get("city") == "Bengaluru")
check("R001 has is_open field", "is_open" in rest)

r = client.get("/api/restaurants/RNOTEXIST")
check("Unknown restaurant returns 404", r.status_code == 404)

r = client.get("/api/restaurants/R001/menu")
check("GET menu for R001 returns 200", r.status_code == 200)

menu = safe_json(r)

check("R001 has 25 dishes", len(menu) == 25, str(len(menu)))
check(
    "Each dish has price field",
    all("price" in d for d in menu)
)
check(
    "Each dish has allergens list",
    all(isinstance(d["allergens"], list) for d in menu)
)

r = client.get(
    "/api/restaurants/R001/menu",
    params={"veg_type": "veg"}
)
check("Menu filter veg_type=veg", r.status_code == 200)

check(
    "All filtered dishes are veg",
    all(d["veg_type"] == "veg" for d in r.json())
)

r = client.get(
    "/api/restaurants/R001/menu",
    params={"jain_only": True}
)
check("Menu filter jain_only", r.status_code == 200)

check(
    "All jain_only dishes are jain_friendly",
    all(d["jain_friendly"] for d in r.json())
)

r = client.get("/api/dishes/D0001")
check("GET /api/dishes/D0001 returns 200", r.status_code == 200)

dish = safe_json(r)

check("D0001 price is 343", dish.get("price") == 343)
check("D0001 restaurant_id is R001", dish.get("restaurant_id") == "R001")

r = client.get("/api/dishes/DNOTEXIST")
check("Unknown dish returns 404", r.status_code == 404)


# ---------------------------------------------------------------------------
# 3. Cart operations
# ---------------------------------------------------------------------------

section("3. Cart operations")

tok = eval_token(city="Bengaluru")

r = client.get("/api/cart", headers=auth(tok))
check("GET /api/cart (empty) returns 200", r.status_code == 200)
check("Empty cart has 0 items", r.json().get("subtotal") == 0)

r = client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 2},
    headers=auth(tok)
)
check("Add D0001 qty=2 returns 200", r.status_code == 200, str(r.status_code))

cart = safe_json(r)

check("Cart has 1 item", len(cart["items"]) == 1)
check("Cart subtotal = 686 (343*2)", cart["subtotal"] == 686, str(cart["subtotal"]))
check("Cart restaurant_id is R001", cart["restaurant_id"] == "R001")

r = client.post(
    "/api/cart/items",
    json={"dish_id": "D0002", "quantity": 1},
    headers=auth(tok)
)
check("Add D0002 qty=1 returns 200", r.status_code == 200)

cart = safe_json(r)

check("Cart now has 2 items", len(cart["items"]) == 2)
check(
    "Cart subtotal is correct",
    cart["subtotal"] == 686 + 286,
    str(cart["subtotal"])
)

r = client.patch(
    "/api/cart/items/D0001",
    json={"quantity": 1},
    headers=auth(tok)
)
check("PATCH quantity D0001 to 1 returns 200", r.status_code == 200)

cart = safe_json(r)

item_d0001 = next(
    (i for i in cart["items"] if i["dish_id"] == "D0001"),
    None
)

check(
    "D0001 quantity updated to 1",
    item_d0001 and item_d0001["quantity"] == 1
)

r = client.delete(
    "/api/cart/items/D0002",
    headers=auth(tok)
)
check("DELETE D0002 from cart returns 200", r.status_code == 200)
check("Cart has 1 item after removal", len(r.json()["items"]) == 1)

r = client.post(
    "/api/cart/items",
    json={"dish_id": "D0026", "quantity": 1},
    headers=auth(tok)
)
check("Cross-restaurant add rejected (409)", r.status_code == 409, str(r.status_code))

r = client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 0},
    headers=auth(tok)
)
check("Quantity 0 rejected (422)", r.status_code == 422)

r = client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 21},
    headers=auth(tok)
)
check("Quantity 21 rejected (422)", r.status_code == 422)

r = client.post(
    "/api/cart/items",
    json={"dish_id": "DNOTEXIST", "quantity": 1},
    headers=auth(tok)
)
check("Non-existent dish rejected (404)", r.status_code == 404)

tok2 = eval_token(city="Mumbai")

r = client.get("/api/cart", headers=auth(tok2))
check("User2 cart is empty (isolated from user1)", r.json()["subtotal"] == 0)


# ---------------------------------------------------------------------------
# 4. Closed restaurant rejection
# ---------------------------------------------------------------------------

section("4. Closed restaurant rejection")

r = client.get(
    "/api/restaurants",
    params={"city": "Bengaluru"}
)

closed = [x for x in r.json() if not x["is_open"]]

if closed:
    closed_id = closed[0]["id"]
    menu_r = client.get(f"/api/restaurants/{closed_id}/menu")

    if menu_r.status_code == 200 and menu_r.json():
        closed_dish_id = menu_r.json()[0]["id"]
        tok_closed = eval_token(city="Bengaluru")

        r = client.post(
            "/api/cart/items",
            json={"dish_id": closed_dish_id, "quantity": 1},
            headers=auth(tok_closed)
        )

        check(
            "Adding item from closed restaurant rejected (409)",
            r.status_code == 409,
            f"restaurant={closed_id}"
        )
    else:
        check("Closed restaurant has dishes to test with", False, "no dishes found")

else:
    r_all = client.get("/api/restaurants")
    closed_all = [x for x in r_all.json() if not x["is_open"]]

    if closed_all:
        closed_id = closed_all[0]["id"]
        menu_r = client.get(f"/api/restaurants/{closed_id}/menu")

        if menu_r.status_code == 200 and menu_r.json():
            closed_dish_id = menu_r.json()[0]["id"]
            tok_closed = eval_token(city=closed_all[0]["city"])

            r = client.post(
                "/api/cart/items",
                json={"dish_id": closed_dish_id, "quantity": 1},
                headers=auth(tok_closed)
            )

            check(
                "Adding item from closed restaurant rejected (409)",
                r.status_code == 409
            )
        else:
            check("Closed restaurant test skipped - no dishes", True)
    else:
        check("Closed restaurant test skipped - none found", True)


# ---------------------------------------------------------------------------
# 5. Order creation and history
# ---------------------------------------------------------------------------

section("5. Order creation and history")

tok3 = eval_token(city="Bengaluru")

client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 1},
    headers=auth(tok3)
)

client.post(
    "/api/cart/items",
    json={"dish_id": "D0005", "quantity": 2},
    headers=auth(tok3)
)

cart_r = client.get("/api/cart", headers=auth(tok3))
expected_total = cart_r.json()["subtotal"]

# Preview and place order using confirmation ID
preview_r = client.post("/api/orders/preview", headers=auth(tok3))

check(
    "POST /api/orders/preview returns 200",
    preview_r.status_code == 200,
    str(preview_r.status_code)
)

if preview_r.status_code == 200:
    confirmation_id = preview_r.json()["confirmation_id"]

    r = client.post(
        "/api/orders",
        json={
            "confirmation_id": confirmation_id,
            "delivery_address": "123 Test Street"
        },
        headers=auth(tok3)
    )
else:
    r = preview_r

check("POST /api/orders returns 201", r.status_code == 201, str(r.status_code))

order = safe_json(r)
order_id = order.get("order_id")

check("Order status is PLACED", order.get("status") == "PLACED")
check(
    "Order total matches cart subtotal",
    order.get("total") == expected_total,
    f"order={order.get('total')} cart={expected_total}"
)
check("Order has 2 items", len(order.get("items", [])) == 2)
check(
    "Order items have price snapshots",
    all("unit_price" in i for i in order.get("items", []))
)
check("Order restaurant_id is R001", order.get("restaurant_id") == "R001")

if order_id is not None:
    r = client.get("/api/cart", headers=auth(tok3))
    check("Cart is empty after order placed", r.json()["subtotal"] == 0)

    r = client.get("/api/orders", headers=auth(tok3))
    check("GET /api/orders returns 200", r.status_code == 200)
    check(
        "Order appears in history",
        any(o["order_id"] == order_id for o in r.json())
    )

    r = client.get(f"/api/orders/{order_id}", headers=auth(tok3))
    check("GET /api/orders/{id} returns 200", r.status_code == 200)
    check("Returns correct order", r.json().get("order_id") == order_id)

    tok2b = eval_token()

    r = client.get(
        f"/api/orders/{order_id}",
        headers=auth(tok2b)
    )
    check("User2 cannot access user3's order (403)", r.status_code == 403)

else:
    check("Order history checks skipped because order creation failed", False)


# ---------------------------------------------------------------------------
# 6. Status simulator
# ---------------------------------------------------------------------------

section("6. Status simulator")

if order_id is not None:

    r = client.post(
        f"/api/orders/{order_id}/next-status",
        headers=auth(tok3)
    )
    check(
        "PLACED -> ACCEPTED",
        r.status_code == 200 and r.json()["status"] == "ACCEPTED",
        safe_json(r).get("status")
    )

    r = client.post(
        f"/api/orders/{order_id}/next-status",
        headers=auth(tok3)
    )
    check(
        "ACCEPTED -> PREPARING",
        r.status_code == 200 and r.json()["status"] == "PREPARING"
    )

    r = client.post(
        f"/api/orders/{order_id}/next-status",
        headers=auth(tok3)
    )
    check(
        "PREPARING -> OUT_FOR_DELIVERY",
        r.status_code == 200 and r.json()["status"] == "OUT_FOR_DELIVERY"
    )

    r = client.post(
        f"/api/orders/{order_id}/next-status",
        headers=auth(tok3)
    )
    check(
        "OUT_FOR_DELIVERY -> DELIVERED",
        r.status_code == 200 and r.json()["status"] == "DELIVERED"
    )

    r = client.post(
        f"/api/orders/{order_id}/next-status",
        headers=auth(tok3)
    )
    check("Cannot advance past DELIVERED (409)", r.status_code == 409)

else:
    check("Status simulator skipped because order creation failed", False)


# ---------------------------------------------------------------------------
# 7. Cancellation
# ---------------------------------------------------------------------------

section("7. Cancellation")

tok4 = eval_token(city="Bengaluru")

client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 1},
    headers=auth(tok4)
)

r = create_order_with_confirmation(tok4)
check("Create order for cancellation test", r.status_code == 201, str(r.status_code))

cancel_order_id = safe_json(r).get("order_id")

if cancel_order_id is not None:
    r = client.post(
        f"/api/orders/{cancel_order_id}/cancel",
        headers=auth(tok4)
    )
    check("Cancel at PLACED returns 200", r.status_code == 200)
    check("Order status is CANCELLED", safe_json(r).get("status") == "CANCELLED")

    r = client.post(
        f"/api/orders/{cancel_order_id}/cancel",
        headers=auth(tok4)
    )
    check("Cannot cancel CANCELLED order (409)", r.status_code == 409)
else:
    check("Cancellation checks skipped because order creation failed", False)


# Cannot cancel after PREPARING
tok5 = eval_token(city="Bengaluru")

client.post(
    "/api/cart/items",
    json={"dish_id": "D0001", "quantity": 1},
    headers=auth(tok5)
)

r = create_order_with_confirmation(tok5)
check("Create order for late cancellation test", r.status_code == 201, str(r.status_code))

late_order_id = safe_json(r).get("order_id")

if late_order_id is not None:
    client.post(
        f"/api/orders/{late_order_id}/next-status",
        headers=auth(tok5)
    )

    client.post(
        f"/api/orders/{late_order_id}/next-status",
        headers=auth(tok5)
    )

    r = client.post(
        f"/api/orders/{late_order_id}/cancel",
        headers=auth(tok5)
    )

    check("Cannot cancel at PREPARING (409)", r.status_code == 409)
else:
    check("Late cancellation test skipped because order creation failed", False)


# ---------------------------------------------------------------------------
# 8. Edge cases
# ---------------------------------------------------------------------------

section("8. Edge cases")

tok6 = eval_token()

# Empty cart: preview should reject the request.
r = client.post(
    "/api/orders/preview",
    headers=auth(tok6)
)

check("Preview from empty cart rejected (422)", r.status_code == 422)

# No token on protected routes
r = client.get("/api/cart")
check("Cart requires auth (401)", r.status_code in (401, 403))

r = client.post("/api/orders", json={})
check("Orders require auth (401)", r.status_code in (401, 403))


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

sys.exit(0 if failed == 0 else 1)
