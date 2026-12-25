"""
mcp_server.py — Twiggy Genie MCP server.

Exposes 8 tools over Streamable HTTP at /mcp.
"""

from typing import Optional

from mcp.server.mcpserver import Context, MCPServer

from app.auth import decode_access_token
from app.db import SessionLocal
from app.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderItem,
    Restaurant,
    User,
)
from app.order_service import (
    preview_order_service,
    place_order_service,
)
from app.routers.restaurants import (
    _restaurant_out,
    _dish_out,
    CITY_CENTRES,
    compute_eta,
)
from app.guardrails import check_dietary, check_allergens


# ---------------------------------------------------------------------------
# Authentication helper
# ---------------------------------------------------------------------------

def _get_user_from_token(token_header: str, db) -> User:
    if not token_header:
        raise ValueError(
            "Missing authorization. Pass your Bearer token."
        )

    header = token_header.strip()

    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    else:
        token = header

    try:
        user_id = decode_access_token(token)
    except Exception:
        raise ValueError("Invalid or expired token")

    user = db.get(User, user_id)

    if not user or not user.is_active:
        raise ValueError(
            "User not found or account deactivated"
        )

    return user


def _token(ctx: Context, authorization: Optional[str]) -> str:
    """Use the HTTP Authorization header; fall back to the tool argument."""
    headers = ctx.headers if ctx else None
    header = headers.get("authorization") if headers else None
    return header or authorization or ""


def _error(msg: str) -> dict:
    return {"error": msg}


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp_server = MCPServer("twiggy-genie")


# ---------------------------------------------------------------------------
# 1. search_restaurants
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="search_restaurants",
    description=(
        "Search for restaurants. Optionally filter by city, cuisine, name, "
        "minimum rating, maximum price band, restaurants offering "
        "vegetarian dishes, maximum dish price, and maximum delivery ETA."
    ),
)
async def search_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    name: Optional[str] = None,
    veg_only: bool = False,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    max_eta: Optional[int] = None,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
    max_dish_price: Optional[int] = None,
) -> dict:

    db = SessionLocal()

    try:
        q = db.query(Restaurant)

        if city:
            q = q.filter(
                Restaurant.city.ilike(f"%{city}%")
            )

        if cuisine:
            q = q.filter(
                Restaurant.cuisine.ilike(f"%{cuisine}%")
            )

        if name:
            q = q.filter(
                Restaurant.name.ilike(f"%{name}%")
            )

        if min_rating is not None:
            q = q.filter(
                Restaurant.rating >= min_rating
            )

        if max_price_band is not None:
            q = q.filter(
                Restaurant.price_band <= max_price_band
            )

        if veg_only:
            vegetarian_ids = (
                db.query(Dish.restaurant_id)
                .filter(Dish.veg_type == "veg")
                .distinct()
            )

            q = q.filter(
                Restaurant.id.in_(vegetarian_ids)
            )

        if max_dish_price is not None:
            dish_query = db.query(
                Dish.restaurant_id
            ).filter(
                Dish.price <= max_dish_price
            )

            if veg_only:
                dish_query = dish_query.filter(
                    Dish.veg_type == "veg"
                )

            affordable_ids = dish_query.distinct()

            q = q.filter(
                Restaurant.id.in_(affordable_ids)
            )

        restaurants = q.order_by(
            Restaurant.rating.desc()
        ).all()

        result = []

        for r in restaurants:
            eta = None

            if r.lat and r.lng:
                u_lat, u_lng = user_lat, user_lng

                if u_lat is None or u_lng is None:
                    u_lat, u_lng = CITY_CENTRES.get(
                        r.city, (r.lat, r.lng)
                    )

                max_prep = (
                    db.query(Dish.prep_minutes)
                    .filter(Dish.restaurant_id == r.id)
                    .order_by(Dish.prep_minutes.desc())
                    .limit(1)
                    .scalar()
                    or 30
                )

                eta = compute_eta(
                    max_prep,
                    r.lat,
                    r.lng,
                    u_lat,
                    u_lng,
                )

            if max_eta is not None and eta is not None:
                if eta > max_eta:
                    continue

            result.append(_restaurant_out(r, eta))

        return {
            "restaurants": result,
            "count": len(result),
        }

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 2. get_menu
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="get_menu",
    description=(
        "Get a restaurant menu by ID. Applies the user's saved "
        "dietary and allergen restrictions, with optional "
        "veg_type, jain_only, max_price, and max_spice filters."
    ),
)
async def get_menu(
    restaurant_id: str,
    veg_type: Optional[str] = None,
    jain_only: bool = False,
    max_price: Optional[int] = None,
    max_spice: Optional[int] = None,
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        restaurant = db.get(Restaurant, restaurant_id)

        if not restaurant:
            return _error(
                f"Restaurant '{restaurant_id}' not found"
            )

        query = db.query(Dish).filter(
            Dish.restaurant_id == restaurant_id
        )

        if veg_type:
            query = query.filter(
                Dish.veg_type == veg_type
            )

        if jain_only:
            query = query.filter(
                Dish.jain_friendly.is_(True)
            )

        if max_price is not None:
            query = query.filter(
                Dish.price <= max_price
            )

        if max_spice is not None:
            query = query.filter(
                Dish.spice_level <= max_spice
            )

        dishes = query.order_by(
            Dish.rating.desc()
        ).all()

        profile = user.profile

        user_diet = (
            profile.diet if profile else "nonveg"
        )

        user_allergens = (
            profile.get_allergen_list()
            if profile else []
        )

        safe_dishes = []

        for dish in dishes:
            item = {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": dish.get_allergen_list(),
            }

            if check_dietary(user_diet, [item]):
                continue

            if check_allergens(user_allergens, [item]):
                continue

            safe_dishes.append(_dish_out(dish))

        return {
            "restaurant_id": restaurant_id,
            "restaurant_name": restaurant.name,
            "is_open": restaurant.is_open,
            "dishes": safe_dishes,
            "count": len(safe_dishes),
        }

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 3. add_to_cart
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="add_to_cart",
    description=(
        "Add a dish to the cart. "
        "dish_id: dataset dish ID. quantity: 1-20. "
        "All cart items must come from the same restaurant."
    ),
)
async def add_to_cart(
    dish_id: str,
    quantity: int,
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    if quantity < 1 or quantity > 20:
        return _error(
            "quantity must be between 1 and 20"
        )

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        dish = db.get(Dish, dish_id)

        if not dish:
            return _error(
                f"Dish '{dish_id}' not found"
            )

        profile = user.profile

        user_diet = (
            profile.diet if profile else "nonveg"
        )

        user_allergens = (
            profile.get_allergen_list()
            if profile else []
        )

        dietary_violations = check_dietary(
            user_diet,
            [{
                "dish_id": dish.id,
                "dish_name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
            }]
        )

        if dietary_violations:
            return _error(
                f"Dietary restriction violation: "
                f"{dietary_violations[0]}"
            )

        allergen_violations = check_allergens(
            user_allergens,
            [{
                "dish_id": dish.id,
                "dish_name": dish.name,
                "allergens": dish.get_allergen_list(),
            }]
        )

        if allergen_violations:
            return _error(
                f"Allergen restriction violation: "
                f"{allergen_violations[0]}"
            )

        restaurant = db.get(
            Restaurant, dish.restaurant_id
        )

        if not restaurant:
            return _error("Restaurant not found")

        if not restaurant.is_open:
            return _error(
                f"Restaurant '{restaurant.name}' "
                "is currently closed"
            )

        cart = db.query(Cart).filter(
            Cart.user_id == user.id
        ).first()

        if not cart:
            cart = Cart(user_id=user.id)
            db.add(cart)
            db.flush()

        if (
            cart.restaurant_id
            and cart.restaurant_id != dish.restaurant_id
        ):
            return _error(
                f"Cart has items from restaurant "
                f"{cart.restaurant_id}. "
                "Clear the cart before adding from "
                "a different restaurant."
            )

        if not cart.restaurant_id:
            cart.restaurant_id = dish.restaurant_id

        existing = db.query(CartItem).filter(
            CartItem.cart_id == cart.id,
            CartItem.dish_id == dish_id,
        ).first()

        if existing:
            new_qty = existing.quantity + quantity

            if new_qty > 20:
                return _error(
                    "Total quantity for this dish "
                    "would exceed 20"
                )

            existing.quantity = new_qty

        else:
            db.add(
                CartItem(
                    cart_id=cart.id,
                    dish_id=dish_id,
                    quantity=quantity,
                )
            )

        db.commit()

        items = db.query(CartItem).filter(
            CartItem.cart_id == cart.id
        ).all()

        subtotal = sum(
            (db.get(Dish, ci.dish_id).price or 0)
            * ci.quantity
            for ci in items
        )

        return {
            "message": (
                f"Added {quantity}x '{dish.name}' to cart"
            ),
            "cart_items": len(items),
            "subtotal": subtotal,
        }

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 4. view_cart
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="view_cart",
    description=(
        "View the current cart with all items and totals."
    ),
)
async def view_cart(
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        cart = db.query(Cart).filter(
            Cart.user_id == user.id
        ).first()

        if not cart or not cart.items:
            return {
                "cart_items": [],
                "subtotal": 0,
                "restaurant_id": None,
                "restaurant_name": None,
            }

        items_out = []
        subtotal = 0

        for ci in cart.items:
            dish = db.get(Dish, ci.dish_id)

            if not dish:
                continue

            line = dish.price * ci.quantity
            subtotal += line

            items_out.append({
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "price": dish.price,
                "quantity": ci.quantity,
                "line_total": line,
            })

        restaurant_name = None

        if cart.restaurant_id:
            restaurant = db.get(
                Restaurant, cart.restaurant_id
            )
            restaurant_name = (
                restaurant.name if restaurant else None
            )

        return {
            "restaurant_id": cart.restaurant_id,
            "restaurant_name": restaurant_name,
            "cart_items": items_out,
            "subtotal": subtotal,
        }

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 5. preview_order
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="preview_order",
    description=(
        "Preview an order from the current cart. "
        "Runs dietary, allergen, and budget guardrails. "
        "Returns a confirmation_id valid for 10 minutes. "
        "Does NOT place the order."
    ),
)
async def preview_order(
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        try:
            return preview_order_service(user, db)
        except ValueError as e:
            return _error(str(e))

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 6. place_order
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="place_order",
    description=(
        "Place an order only after preview_order returns "
        "a valid confirmation_id and the user explicitly "
        "approves. The confirmation must be valid, unused, "
        "unexpired, and the cart must not have changed."
    ),
)
async def place_order(
    confirmation_id: str,
    delivery_address: Optional[str] = None,
    confirm_high_value: bool = False,
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        try:
            return place_order_service(
                user=user,
                db=db,
                confirmation_id=confirmation_id,
                delivery_address=delivery_address,
                confirm_high_value=confirm_high_value,
            )

        except ValueError as e:
            return _error(str(e))

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 7. track_order
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="track_order",
    description=(
        "Track the status of an order. "
        "Only the order owner can track it."
    ),
)
async def track_order(
    order_id: int,
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        order = db.get(Order, order_id)

        if not order:
            return _error(
                f"Order #{order_id} not found"
            )

        if order.user_id != user.id:
            return _error(
                "Access denied: this order "
                "does not belong to you"
            )

        restaurant = db.get(
            Restaurant, order.restaurant_id
        )

        items_out = [
            {
                "dish_id": oi.dish_id,
                "dish_name": oi.dish_name,
                "unit_price": oi.unit_price,
                "quantity": oi.quantity,
                "line_total": (
                    oi.unit_price * oi.quantity
                ),
            }
            for oi in order.items
        ]

        return {
            "order_id": order.id,
            "status": order.status,
            "restaurant_name": (
                restaurant.name if restaurant else None
            ),
            "total": order.total,
            "delivery_address": order.delivery_address,
            "items": items_out,
            "created_at": order.created_at.isoformat(),
        }

    finally:
        db.close()


# ---------------------------------------------------------------------------
# 8. cancel_order
# ---------------------------------------------------------------------------

@mcp_server.tool(
    name="cancel_order",
    description=(
        "Cancel an order. Only allowed in PLACED "
        "or ACCEPTED status. Only the order owner "
        "can cancel."
    ),
)
async def cancel_order(
    order_id: int,
    authorization: Optional[str] = None,
    ctx: Context = None,
) -> dict:

    CANCELLABLE = {"PLACED", "ACCEPTED"}

    db = SessionLocal()

    try:
        try:
            user = _get_user_from_token(
                _token(ctx, authorization), db
            )
        except ValueError as e:
            return _error(str(e))

        order = db.get(Order, order_id)

        if not order:
            return _error(
                f"Order #{order_id} not found"
            )

        if order.user_id != user.id:
            return _error(
                "Access denied: this order "
                "does not belong to you"
            )

        if order.status not in CANCELLABLE:
            return _error(
                f"Cannot cancel order in "
                f"'{order.status}' status. "
                "Cancellation is only allowed "
                "before PREPARING."
            )

        order.status = "CANCELLED"

        db.commit()
        db.refresh(order)

        return {
            "order_id": order.id,
            "status": order.status,
            "message": (
                f"Order #{order.id} has been cancelled."
            ),
        }

    finally:
        db.close()