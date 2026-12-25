"""
routers/orders.py — Order management and status simulator.

POST /api/orders/preview       — preview cart, run guardrails, get confirmation_id
POST /api/orders               — place order (requires confirmation_id from preview)
GET  /api/orders               — list all orders for the authenticated user
GET  /api/orders/{order_id}    — get a single order
POST /api/orders/{order_id}/next-status — advance order to the next lifecycle stage
POST /api/orders/{order_id}/cancel      — cancel an order (only before PREPARING)

Order lifecycle:
  PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED

Cancellation is allowed at PLACED or ACCEPTED.
Prices are always calculated from the database — the client never supplies them.
The cart is cleared only after a successful order creation.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user
from app.models import Cart, CartItem, Dish, Order, OrderItem, Restaurant, User, UserProfile
from app.order_service import preview_order_service, place_order_service

router = APIRouter(prefix="/api/orders", tags=["Orders"])


# ---------------------------------------------------------------------------
# Order lifecycle
# ---------------------------------------------------------------------------

STATUS_SEQUENCE = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}


def _next_status(current: str) -> str | None:
    """Return the next status in the lifecycle, or None if already at the end."""
    try:
        idx = STATUS_SEQUENCE.index(current)
    except ValueError:
        return None
    if idx + 1 >= len(STATUS_SEQUENCE):
        return None
    return STATUS_SEQUENCE[idx + 1]


# ---------------------------------------------------------------------------
# Pydantic response schemas
# ---------------------------------------------------------------------------

class OrderItemOut(BaseModel):
    dish_id:    str
    dish_name:  str
    unit_price: int
    quantity:   int
    line_total: int


class OrderOut(BaseModel):
    order_id:         int
    restaurant_id:    str
    restaurant_name:  str | None
    status:           str
    total:            int
    delivery_address: str | None
    items:            list[OrderItemOut]
    created_at:       str


class CreateOrderRequest(BaseModel):
    """
    confirmation_id is required — obtain it from POST /api/orders/preview first.
    confirm_high_value must be True when total > ₹2,000.
    """
    confirmation_id:    str
    delivery_address:   str | None = None
    delivery_lat:       float | None = None
    delivery_lng:       float | None = None
    confirm_high_value: bool = False


# ---------------------------------------------------------------------------
# Helper — build OrderOut from an Order ORM object
# ---------------------------------------------------------------------------

def _build_order_out(order: Order, db: Session) -> dict:
    r = db.get(Restaurant, order.restaurant_id)
    items = []
    for oi in order.items:
        items.append({
            "dish_id":    oi.dish_id,
            "dish_name":  oi.dish_name,
            "unit_price": oi.unit_price,
            "quantity":   oi.quantity,
            "line_total": oi.unit_price * oi.quantity,
        })
    return {
        "order_id":         order.id,
        "restaurant_id":    order.restaurant_id,
        "restaurant_name":  r.name if r else None,
        "status":           order.status,
        "total":            order.total,
        "delivery_address": order.delivery_address,
        "items":            items,
        "created_at":       order.created_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# POST /api/orders/preview  — validate cart, run guardrails, get confirmation_id
# ---------------------------------------------------------------------------

@router.post("/preview", status_code=status.HTTP_200_OK)
def preview_order(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Run dietary, allergen, and budget guardrails against the current cart.
    Returns a confirmation_id valid for 10 minutes.
    Pass this confirmation_id to POST /api/orders to place the order.
    """
    try:
        result = preview_order_service(current_user, db)
        return result
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(e))


# ---------------------------------------------------------------------------
# POST /api/orders  — place order (requires confirmation_id from preview)
# ---------------------------------------------------------------------------

@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    body: CreateOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Place an order. Requires a valid confirmation_id from POST /api/orders/preview.
    Re-runs all guardrails before creating the order.
    """
    try:
        result = place_order_service(
            user=current_user,
            db=db,
            confirmation_id=body.confirmation_id,
            delivery_address=body.delivery_address,
            confirm_high_value=body.confirm_high_value,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )

    # place_order_service returns a plain dict — wrap it in a minimal OrderOut
    # by loading the order from DB for the full response.
    order = db.get(Order, result["order_id"])
    return _build_order_out(order, db)


# ---------------------------------------------------------------------------
# GET /api/orders  — list user's orders
# ---------------------------------------------------------------------------

@router.get("", response_model=list[OrderOut])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orders = (
        db.query(Order)
        .filter(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return [_build_order_out(o, db) for o in orders]


# ---------------------------------------------------------------------------
# GET /api/orders/{order_id}  — single order
# ---------------------------------------------------------------------------

@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    # Ownership check — users can only see their own orders
    if order.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return _build_order_out(order, db)


# ---------------------------------------------------------------------------
# POST /api/orders/{order_id}/next-status  — status simulator
# ---------------------------------------------------------------------------

@router.post("/{order_id}/next-status", response_model=OrderOut)
def advance_status(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Advance the order to the next lifecycle stage.
    This endpoint simulates what would normally be driven by the restaurant
    system. It is deterministic and always moves exactly one step forward.
    """
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    if order.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    next_st = _next_status(order.status)
    if next_st is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order is already in final status: {order.status!r}",
        )

    order.status = next_st
    db.commit()
    db.refresh(order)
    return _build_order_out(order, db)


# ---------------------------------------------------------------------------
# POST /api/orders/{order_id}/cancel
# ---------------------------------------------------------------------------

@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    if order.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel an order in {order.status!r} status. "
                   f"Cancellation is only allowed before PREPARING.",
        )

    order.status = "CANCELLED"
    db.commit()
    db.refresh(order)
    return _build_order_out(order, db)
