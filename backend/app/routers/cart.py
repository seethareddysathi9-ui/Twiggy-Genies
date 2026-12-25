"""
routers/cart.py — Cart management endpoints.

All endpoints require authentication. Each user has exactly one cart.

POST   /api/cart/items           — add a dish to the cart
GET    /api/cart                 — view the cart with totals
PATCH  /api/cart/items/{dish_id} — update quantity of a dish in the cart
DELETE /api/cart/items/{dish_id} — remove a dish from the cart
DELETE /api/cart                 — clear the entire cart

Business rules enforced here:
- All items in a cart must come from the same restaurant.
- Quantity must be between 1 and 20.
- The restaurant must exist.
- The dish must belong to that restaurant.
- Prices are always read from the database — never trusted from the client.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user
from app.models import Cart, CartItem, Dish, Restaurant, User

router = APIRouter(prefix="/api/cart", tags=["Cart"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class AddItemRequest(BaseModel):
    dish_id:  str
    quantity: int = 1

    @field_validator("quantity")
    @classmethod
    def qty_range(cls, v: int) -> int:
        if v < 1 or v > 20:
            raise ValueError("Quantity must be between 1 and 20")
        return v


class UpdateItemRequest(BaseModel):
    quantity: int

    @field_validator("quantity")
    @classmethod
    def qty_range(cls, v: int) -> int:
        if v < 1 or v > 20:
            raise ValueError("Quantity must be between 1 and 20")
        return v


class CartItemOut(BaseModel):
    dish_id:      str
    name:         str
    veg_type:     str
    price:        int
    quantity:     int
    line_total:   int


class CartOut(BaseModel):
    cart_id:       int
    restaurant_id: str | None
    restaurant_name: str | None
    items:         list[CartItemOut]
    subtotal:      int


# ---------------------------------------------------------------------------
# Helper — get or create a cart for the authenticated user
# ---------------------------------------------------------------------------

def _get_or_create_cart(user_id: int, db: Session) -> Cart:
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.flush()
    return cart


def _build_cart_out(cart: Cart, db: Session) -> dict:
    items = []
    subtotal = 0
    for ci in cart.items:
        dish = db.get(Dish, ci.dish_id)
        if not dish:
            continue
        line = dish.price * ci.quantity
        subtotal += line
        items.append({
            "dish_id":    dish.id,
            "name":       dish.name,
            "veg_type":   dish.veg_type,
            "price":      dish.price,
            "quantity":   ci.quantity,
            "line_total": line,
        })
    restaurant_name = None
    if cart.restaurant_id:
        r = db.get(Restaurant, cart.restaurant_id)
        restaurant_name = r.name if r else None

    return {
        "cart_id":         cart.id,
        "restaurant_id":   cart.restaurant_id,
        "restaurant_name": restaurant_name,
        "items":           items,
        "subtotal":        subtotal,
    }


# ---------------------------------------------------------------------------
# GET /api/cart
# ---------------------------------------------------------------------------

@router.get("", response_model=CartOut)
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cart = _get_or_create_cart(current_user.id, db)
    db.commit()
    return _build_cart_out(cart, db)


# ---------------------------------------------------------------------------
# POST /api/cart/items
# ---------------------------------------------------------------------------

@router.post("/items", response_model=CartOut, status_code=status.HTTP_200_OK)
def add_item(
    body: AddItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Validate dish exists
    dish = db.get(Dish, body.dish_id)
    if not dish:
        raise HTTPException(status_code=404, detail=f"Dish {body.dish_id!r} not found")

    # Validate restaurant is open
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    if not restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Restaurant {restaurant.name!r} is currently closed",
        )

    cart = _get_or_create_cart(current_user.id, db)

    # Enforce single-restaurant rule
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Your cart already has items from {cart.restaurant_id}. "
                "Clear the cart before adding items from a different restaurant."
            ),
        )

    # Set the cart's restaurant if not already set
    if not cart.restaurant_id:
        cart.restaurant_id = dish.restaurant_id

    # Add or increment the item
    existing = db.query(CartItem).filter(
        CartItem.cart_id == cart.id,
        CartItem.dish_id == body.dish_id,
    ).first()

    if existing:
        new_qty = existing.quantity + body.quantity
        if new_qty > 20:
            raise HTTPException(status_code=422, detail="Total quantity for this dish would exceed 20")
        existing.quantity = new_qty
    else:
        item = CartItem(cart_id=cart.id, dish_id=body.dish_id, quantity=body.quantity)
        db.add(item)

    db.commit()
    db.refresh(cart)
    return _build_cart_out(cart, db)


# ---------------------------------------------------------------------------
# PATCH /api/cart/items/{dish_id}
# ---------------------------------------------------------------------------

@router.patch("/items/{dish_id}", response_model=CartOut)
def update_item(
    dish_id: str,
    body: UpdateItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cart = db.query(Cart).filter(Cart.user_id == current_user.id).first()
    if not cart:
        raise HTTPException(status_code=404, detail="Cart is empty")

    item = db.query(CartItem).filter(
        CartItem.cart_id == cart.id,
        CartItem.dish_id == dish_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail=f"Dish {dish_id!r} not in cart")

    item.quantity = body.quantity
    db.commit()
    db.refresh(cart)
    return _build_cart_out(cart, db)


# ---------------------------------------------------------------------------
# DELETE /api/cart/items/{dish_id}
# ---------------------------------------------------------------------------

@router.delete("/items/{dish_id}", response_model=CartOut)
def remove_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cart = db.query(Cart).filter(Cart.user_id == current_user.id).first()
    if not cart:
        raise HTTPException(status_code=404, detail="Cart is empty")

    item = db.query(CartItem).filter(
        CartItem.cart_id == cart.id,
        CartItem.dish_id == dish_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail=f"Dish {dish_id!r} not in cart")

    db.delete(item)

    # If cart is now empty, clear the restaurant association
    remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
    if remaining == 0:
        cart.restaurant_id = None

    db.commit()
    db.refresh(cart)
    return _build_cart_out(cart, db)


# ---------------------------------------------------------------------------
# DELETE /api/cart  — clear entire cart
# ---------------------------------------------------------------------------

@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cart = db.query(Cart).filter(Cart.user_id == current_user.id).first()
    if cart:
        db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
        cart.restaurant_id = None
        db.commit()
