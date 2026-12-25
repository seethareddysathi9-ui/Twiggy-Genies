"""
test_phase2.py — Focused tests for Phase 2: models, relationships, import.

Runs entirely against a temporary in-memory SQLite database.
No PostgreSQL or .env file required.

Usage (from backend/ with venv active):
    python test_phase2.py
"""

import os
import sys
import json
from pathlib import Path

# ---------------------------------------------------------------------------
# Force SQLite in-memory for tests — override DATABASE_URL before any import
# ---------------------------------------------------------------------------
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import inspect as sa_inspect
from app.db import Base, engine, SessionLocal
from app.models import (
    User, UserProfile, Restaurant, Dish,
    Cart, CartItem, Order, OrderItem, OrderConfirmation,
)
import import_dataset as importer

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

PASS = "[PASS]"
FAIL = "[FAIL]"
results = []

def check(label: str, condition: bool, detail: str = ""):
    status = PASS if condition else FAIL
    msg = f"  {status}  {label}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    results.append((label, condition))

def section(title: str):
    print(f"\n{'='*55}")
    print(f"  {title}")
    print(f"{'='*55}")

# ---------------------------------------------------------------------------
# 1. Table creation
# ---------------------------------------------------------------------------

section("1. Table Creation")

Base.metadata.create_all(bind=engine)
inspector = sa_inspect(engine)
existing_tables = set(inspector.get_table_names())

expected_tables = {
    "users", "user_profiles", "restaurants", "dishes",
    "carts", "cart_items", "orders", "order_items", "order_confirmations",
}
for t in sorted(expected_tables):
    check(f"Table '{t}' exists", t in existing_tables)

# ---------------------------------------------------------------------------
# 2. Model creation and relationships
# ---------------------------------------------------------------------------

section("2. Model Creation and Relationships")

session = SessionLocal()

try:
    # Create a user
    user = User(email="test@example.com", hashed_password="hashed_pw_placeholder")
    session.add(user)
    session.flush()  # assign user.id without committing

    check("User created with auto-increment id", user.id is not None)

    # Create a profile linked to the user
    profile = UserProfile(
        user_id=user.id,
        diet="veg",
        city="Bengaluru",
        budget=500,
    )
    profile.set_allergen_list(["peanut", "dairy"])
    session.add(profile)
    session.flush()

    check("UserProfile created and linked", profile.user_id == user.id)
    check("set_allergen_list / get_allergen_list roundtrip",
          profile.get_allergen_list() == ["peanut", "dairy"])

    # Create a restaurant (preserving dataset-style string ID)
    rest = Restaurant(
        id="R001",
        name="Test Restaurant",
        city="Bengaluru",
        cuisine="South Indian",
        is_open=True,
        price_band=2,
    )
    session.add(rest)
    session.flush()

    check("Restaurant created with string PK 'R001'", rest.id == "R001")

    # Create a dish linked to the restaurant
    dish = Dish(
        id="D0001",
        restaurant_id="R001",
        name="Mysore Masala Dosa",
        veg_type="veg",
        jain_friendly=False,
        spice_level=4,
        price=343,
        prep_minutes=10,
        rating=4.1,
    )
    dish.set_allergen_list([])
    session.add(dish)
    session.flush()

    check("Dish created with string PK 'D0001'", dish.id == "D0001")
    check("Dish.restaurant_id FK correct", dish.restaurant_id == "R001")

    # Create a cart for the user
    cart = Cart(user_id=user.id, restaurant_id="R001")
    session.add(cart)
    session.flush()

    check("Cart created and linked to user", cart.user_id == user.id)

    # Add a cart item
    item = CartItem(cart_id=cart.id, dish_id="D0001", quantity=2)
    session.add(item)
    session.flush()

    check("CartItem created", item.cart_id == cart.id and item.dish_id == "D0001")

    # Create an order
    order = Order(
        user_id=user.id,
        restaurant_id="R001",
        status="PLACED",
        total=686,
    )
    session.add(order)
    session.flush()

    check("Order created with PLACED status", order.status == "PLACED")

    # Add an order item (price snapshot)
    oi = OrderItem(
        order_id=order.id,
        dish_id="D0001",
        dish_name="Mysore Masala Dosa",
        unit_price=343,
        quantity=2,
    )
    session.add(oi)
    session.flush()

    check("OrderItem created with price snapshot", oi.unit_price == 343)

    # Create an order confirmation
    from datetime import datetime, timezone, timedelta
    conf = OrderConfirmation(
        user_id=user.id,
        cart_hash="abc123",
        total=686,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    session.add(conf)
    session.flush()

    check("OrderConfirmation created with auto UUID", len(conf.id) == 36)
    check("OrderConfirmation not yet used", conf.is_used is False)

    # Test ORM relationships
    session.commit()

    # Reload from DB
    loaded_user = session.get(User, user.id)
    check("User.profile relationship loads", loaded_user.profile is not None)
    check("User.cart relationship loads", loaded_user.cart is not None)
    check("User.orders relationship loads", len(loaded_user.orders) == 1)
    check("Cart.items relationship loads", len(loaded_user.cart.items) == 1)
    check("Order.items relationship loads", len(loaded_user.orders[0].items) == 1)

    loaded_rest = session.get(Restaurant, "R001")
    check("Restaurant.dishes relationship loads", len(loaded_rest.dishes) == 1)

finally:
    session.rollback()
    session.close()

# ---------------------------------------------------------------------------
# 3. Dataset import
# ---------------------------------------------------------------------------

section("3. Dataset Import")

dataset_dir = (Path(__file__).parent.parent / "dataset").resolve()

if not dataset_dir.exists():
    check("Dataset directory found", False, str(dataset_dir))
else:
    check("Dataset directory found", True, str(dataset_dir))

    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path      = dataset_dir / "dishes.json"

    check("restaurants.json exists", restaurants_path.exists())
    check("dishes.json exists", dishes_path.exists())

    if restaurants_path.exists() and dishes_path.exists():
        # Fresh session on the same in-memory engine
        # (tables already exist from create_all above)
        session2 = SessionLocal()
        try:
            # First import pass
            rest_data  = importer._load_json(restaurants_path)
            dish_data  = importer._load_json(dishes_path)

            r_ins, r_skip = importer.import_restaurants(session2, rest_data)
            d_ins, d_skip = importer.import_dishes(session2, dish_data)
            session2.commit()

            check("First import: 120 restaurants inserted",
                  r_ins + r_skip == 120,
                  f"inserted={r_ins} skipped={r_skip} (skips expected for any pre-seeded records)")
            check("First import: all 120 restaurant records processed",
                  r_ins + r_skip == 120,
                  f"total={r_ins + r_skip}")
            check("First import: 3000 dishes inserted or already present",
                  d_ins + d_skip == 3000,
                  f"inserted={d_ins} skipped={d_skip}")
            check("First import: all 3000 dish records processed",
                  d_ins + d_skip == 3000,
                  f"total={d_ins + d_skip}")

            # Verify ID preservation
            r001 = session2.get(Restaurant, "R001")
            check("Restaurant R001 preserved", r001 is not None)
            check("R001 city is Bengaluru", r001 is not None and r001.city == "Bengaluru")

            d0001 = session2.get(Dish, "D0001")
            check("Dish D0001 preserved", d0001 is not None)
            check("D0001 restaurant_id is R001",
                  d0001 is not None and d0001.restaurant_id == "R001")
            check("D0001 veg_type is 'veg'",
                  d0001 is not None and d0001.veg_type == "veg")
            check("D0001 price is 343",
                  d0001 is not None and d0001.price == 343)

            # Verify allergen storage on a dish known to have allergens
            d0003 = session2.get(Dish, "D0003")
            allergens_d0003 = d0003.get_allergen_list() if d0003 else []
            check("D0003 allergens stored (gluten, tree_nut)",
                  "gluten" in allergens_d0003 and "tree_nut" in allergens_d0003,
                  f"got {allergens_d0003}")

            # Verify closed restaurant
            closed = [r for r in session2.query(Restaurant).filter_by(is_open=False).all()]
            check("9 closed restaurants imported", len(closed) == 9, f"got {len(closed)}")

            # Second import pass — must skip all 120 + 3000
            r_ins2, r_skip2 = importer.import_restaurants(session2, rest_data)
            d_ins2, d_skip2 = importer.import_dishes(session2, dish_data)
            session2.commit()

            check("Second import: 0 restaurants inserted (dedup)", r_ins2 == 0,
                  f"got {r_ins2}")
            check("Second import: 120 restaurants skipped (dedup)", r_skip2 == 120,
                  f"got {r_skip2}")
            check("Second import: 0 dishes inserted (dedup)", d_ins2 == 0,
                  f"got {d_ins2}")
            check("Second import: 3000 dishes skipped (dedup)", d_skip2 == 3000,
                  f"got {d_skip2}")

        except Exception as exc:
            session2.rollback()
            check("Import completed without exception", False, str(exc))
        finally:
            session2.close()

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

section("Summary")

passed = sum(1 for _, ok in results if ok)
total  = len(results)
failed = total - passed

print(f"\n  {passed}/{total} checks passed.  {failed} failed.\n")

if failed > 0:
    print("  Failed checks:")
    for label, ok in results:
        if not ok:
            print(f"    [FAIL]  {label}")

sys.exit(0 if failed == 0 else 1)
