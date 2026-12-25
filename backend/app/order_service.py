"""
order_service.py — Shared order business logic for REST router and MCP server.

Both `preview_order` and `place_order` in routers/orders.py and mcp_server.py
call these functions so the guardrail logic is enforced exactly once.

preview_order_service:
  - Runs dietary, allergen, and budget guardrails.
  - Hashes the current cart state.
  - Creates and stores an OrderConfirmation with a 10-minute expiry.
  - Returns the confirmation ID, total, and any warnings.

place_order_service:
  - Requires a valid, unexpired, unused confirmation ID.
  - Verifies the confirmation belongs to this user.
  - Verifies the cart hasn't changed since preview (hash comparison).
  - Re-runs dietary and allergen guardrails (never trusts preview alone).
  - Enforces the ₹2,000 budget threshold.
  - Creates the order and clears the cart in a single transaction.
  - Marks the confirmation as used.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import update

from app.guardrails import (
    BUDGET_THRESHOLD,
    check_allergens,
    check_budget,
    check_dietary,
    compute_cart_hash,
)
from app.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)

CONFIRMATION_TTL_MINUTES = 10


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_cart_items(cart: Cart, db: Session) -> tuple[list[dict], list[dict]]:
    """
    Build two parallel lists from the cart:
      - guardrail_items: used by check_dietary / check_allergens
      - order_items_data: used to create OrderItem rows

    Returns (guardrail_items, order_items_data).
    Raises ValueError if a dish is not found.
    """
    db_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not db_items:
        raise ValueError("Cart is empty")

    guardrail_items = []
    order_items_data = []

    for ci in db_items:
        dish = db.get(Dish, ci.dish_id)
        if not dish:
            raise ValueError(f"Dish '{ci.dish_id}' not found in database")

        guardrail_items.append({
            "dish_id":      dish.id,
            "dish_name":    dish.name,
            "veg_type":     dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "allergens":    dish.get_allergen_list(),
            "price":        dish.price,
        })
        order_items_data.append({
            "dish_id":    dish.id,
            "dish_name":  dish.name,
            "unit_price": dish.price,
            "quantity":   ci.quantity,
        })

    return guardrail_items, order_items_data


def _get_profile(user: User, db: Session) -> Optional[UserProfile]:
    return db.query(UserProfile).filter(UserProfile.user_id == user.id).first()


# ---------------------------------------------------------------------------
# preview_order_service
# ---------------------------------------------------------------------------

def preview_order_service(user: User, db: Session) -> dict:
    """
    Validate the cart, run guardrails, and create an OrderConfirmation.

    Returns a dict with:
      confirmation_id, total, items, warnings, requires_extra_confirmation

    Raises ValueError with a descriptive message on any hard failure.
    """
    cart = db.query(Cart).filter(Cart.user_id == user.id).first()
    if not cart or not cart.restaurant_id:
        raise ValueError("Cart is empty")

    restaurant = db.get(Restaurant, cart.restaurant_id)
    if not restaurant:
        raise ValueError("Restaurant not found")
    if not restaurant.is_open:
        raise ValueError(f"Restaurant '{restaurant.name}' is currently closed")

    guardrail_items, order_items_data = _build_cart_items(cart, db)

    # --- Guardrails ---
    profile = _get_profile(user, db)
    user_diet      = profile.diet if profile else "nonveg"
    user_allergens = profile.get_allergen_list() if profile else []
    user_budget    = profile.budget if profile else 0

    diet_violations = check_dietary(user_diet, guardrail_items)
    if diet_violations:
        msgs = "; ".join(f"{v.dish_name}: {v.reason}" for v in diet_violations)
        raise ValueError(f"Dietary guardrail violation: {msgs}")

    allergen_violations = check_allergens(user_allergens, guardrail_items)
    if allergen_violations:
        msgs = "; ".join(
            f"{v.dish_name} contains {v.allergen}" for v in allergen_violations
        )
        raise ValueError(f"Allergen guardrail violation: {msgs}")

    # --- Total ---
    total = sum(d["price"] * oi["quantity"]
                for d, oi in zip(guardrail_items, order_items_data))

    # --- Budget check (soft warning, not a hard block at preview time) ---
    budget_status = check_budget(total, user_budget)

    # --- Cart hash ---
    hash_input = [
    {
        "dish_id": oi["dish_id"],
        "quantity": oi["quantity"],
        "price": oi["unit_price"],
    }
    for oi in order_items_data
    ]
    cart_hash = compute_cart_hash(hash_input)

    # --- Store confirmation ---
    conf = OrderConfirmation(
        id=str(uuid.uuid4()),
        user_id=user.id,
        cart_hash=cart_hash,
        total=total,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES),
        is_used=False,
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)

    # Build preview items for the response
    preview_items = [
        {
            "dish_id":    d["dish_id"],
            "name":       d["dish_name"],
            "veg_type":   d["veg_type"],
            "allergens":  d["allergens"],
            "unit_price": d["price"],
            "quantity":   oi["quantity"],
            "line_total": d["price"] * oi["quantity"],
        }
        for d, oi in zip(guardrail_items, order_items_data)
    ]

    warnings = []
    if budget_status["over_threshold"]:
        warnings.append(
            f"Order total ₹{total} exceeds ₹{BUDGET_THRESHOLD}. "
            "You must pass confirm_high_value=true when calling place_order."
        )
    if budget_status["over_user_budget"]:
        warnings.append(
            f"Order total ₹{total} exceeds your budget of ₹{user_budget}."
        )

    return {
        "confirmation_id":           conf.id,
        "restaurant_id":             restaurant.id,
        "restaurant_name":           restaurant.name,
        "items":                     preview_items,
        "total":                     total,
        "expires_in_minutes":        CONFIRMATION_TTL_MINUTES,
        "requires_extra_confirmation": budget_status["requires_extra_confirmation"],
        "warnings":                  warnings,
        "note": (
            "Call place_order with this confirmation_id to place the order. "
            "Confirmation expires in 10 minutes. Cart must not change."
        ),
    }


# ---------------------------------------------------------------------------
# place_order_service
# ---------------------------------------------------------------------------

def place_order_service(
    user: User,
    db: Session,
    confirmation_id: str,
    delivery_address: Optional[str] = None,
    confirm_high_value: bool = False,
) -> dict:
    """
    Validate the confirmation, re-run guardrails, create the order.

    Returns a dict with order details on success.
    Raises ValueError with a descriptive message on any failure.
    """
    if not confirmation_id:
        raise ValueError("confirmation_id is required. Call preview_order first.")

    # --- Load and validate confirmation ---
    conf = db.get(OrderConfirmation, confirmation_id)

    if conf is None:
        raise ValueError("Invalid confirmation ID")
    if conf.user_id != user.id:
        raise ValueError("Confirmation ID does not belong to this user")
    if conf.is_used:
        raise ValueError("Confirmation ID has already been used")
    expires_at = conf.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise ValueError("Confirmation ID has expired. Call preview_order again.")

    # --- Reload cart and re-verify hash ---
    cart = db.query(Cart).filter(Cart.user_id == user.id).first()
    if not cart or not cart.restaurant_id:
        raise ValueError("Cart is empty or was cleared after preview")

    db_items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not db_items:
        raise ValueError("Cart is empty")

    current_hash_input = [
    {
        "dish_id": ci.dish_id,
        "quantity": ci.quantity,
        "price": db.get(Dish, ci.dish_id).price,
    }
    for ci in db_items
]
    current_hash = compute_cart_hash(current_hash_input)

    if current_hash != conf.cart_hash:
        raise ValueError(
            "Cart has changed since preview. Call preview_order again to get a new confirmation."
        )

    # --- Re-load restaurant ---
    restaurant = db.get(Restaurant, cart.restaurant_id)
    if not restaurant:
        raise ValueError("Restaurant not found")
    if not restaurant.is_open:
        raise ValueError(f"Restaurant '{restaurant.name}' is now closed")

    # --- Re-run guardrails (never trust preview alone) ---
    guardrail_items, order_items_data = _build_cart_items(cart, db)

    profile = _get_profile(user, db)
    user_diet      = profile.diet if profile else "nonveg"
    user_allergens = profile.get_allergen_list() if profile else []
    user_budget    = profile.budget if profile else 0

    diet_violations = check_dietary(user_diet, guardrail_items)
    if diet_violations:
        msgs = "; ".join(f"{v.dish_name}: {v.reason}" for v in diet_violations)
        raise ValueError(f"Dietary guardrail violation: {msgs}")

    allergen_violations = check_allergens(user_allergens, guardrail_items)
    if allergen_violations:
        msgs = "; ".join(
            f"{v.dish_name} contains {v.allergen}" for v in allergen_violations
        )
        raise ValueError(f"Allergen guardrail violation: {msgs}")

    # --- Recalculate total from DB (never trust stored total) ---
    total = sum(d["price"] * oi["quantity"]
                for d, oi in zip(guardrail_items, order_items_data))

    # --- Budget threshold enforcement ---
    budget_status = check_budget(total, user_budget)
    if budget_status["requires_extra_confirmation"] and not confirm_high_value:
        raise ValueError(
            f"Order total ₹{total} exceeds ₹{BUDGET_THRESHOLD}. "
            "Pass confirm_high_value=true to confirm you want to proceed."
        )

    # --- Delivery address ---
    addr = delivery_address
    if not addr and profile:
        addr = profile.address
    # Atomically claim the confirmation.
    claim_result = db.execute(
    update(OrderConfirmation)
    .where(
        OrderConfirmation.id == confirmation_id,
        OrderConfirmation.user_id == user.id,
        OrderConfirmation.is_used.is_(False),
    )
    .values(is_used=True)
)

    if claim_result.rowcount != 1:
       db.rollback()
       raise ValueError("Confirmation ID has already been used")
    # --- Create order and mark confirmation used — single transaction ---
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total=total,
        delivery_address=addr,
    )
    db.add(order)
    db.flush()  # get order.id

    for oi_data in order_items_data:
        db.add(OrderItem(
            order_id=order.id,
            dish_id=oi_data["dish_id"],
            dish_name=oi_data["dish_name"],
            unit_price=oi_data["unit_price"],
            quantity=oi_data["quantity"],
        ))

    # Mark confirmation used and link to order
    conf.is_used  = True
    conf.order_id = order.id

    # Clear cart
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None

    db.commit()
    db.refresh(order)

    return {
        "order_id":         order.id,
        "status":           order.status,
        "restaurant_name":  restaurant.name,
        "total":            order.total,
        "delivery_address": order.delivery_address,
        "items_count":      len(order_items_data),
        "message":          f"Order #{order.id} placed successfully!",
    }
