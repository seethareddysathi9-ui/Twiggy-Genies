"""
models.py — SQLAlchemy ORM models for Twiggy Genie.

Tables:
  users             — login credentials
  user_profiles     — dietary preferences, allergens, city, budget
  restaurants       — dataset restaurants (R001–R120)
  dishes            — dataset dishes (D0001–D3000)
  carts             — one active cart per user
  cart_items        — items in a cart
  orders            — placed orders
  order_items       — snapshot of items at order time
  order_confirmations — short-lived tokens produced by preview_order
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey,
    Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db import Base


# ---------------------------------------------------------------------------
# Helper — UTC timestamp default
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

class User(Base):
    """Stores login credentials. Passwords are stored as bcrypt hashes."""
    __tablename__ = "users"

    id       = Column(Integer, primary_key=True, index=True)
    email    = Column(String(255), unique=True, nullable=False, index=True)
    # hashed_password stores the bcrypt hash — never the plaintext password
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    # One-to-one: each user has one profile
    profile = relationship("UserProfile", back_populates="user", uselist=False,
                           cascade="all, delete-orphan")

    # One-to-one: each user has one active cart
    cart = relationship("Cart", back_populates="user", uselist=False,
                        cascade="all, delete-orphan")

    # One-to-many: a user can have many orders
    orders = relationship("Order", back_populates="user",
                          cascade="all, delete-orphan")

    def __repr__(self):
        return f"<User id={self.id} email={self.email!r}>"


# ---------------------------------------------------------------------------
# UserProfile
# ---------------------------------------------------------------------------

class UserProfile(Base):
    """
    Dietary preferences and personal details for a user.

    allergens  — comma-separated list of allergen tokens the user avoids
                 e.g. "peanut,dairy,gluten"
    diet       — one of: veg, jain, eggetarian, nonveg
    """
    __tablename__ = "user_profiles"

    id      = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                     unique=True, nullable=False, index=True)

    # Personal details
    name    = Column(String(255), nullable=True)
    phone   = Column(String(20),  nullable=True)
    city    = Column(String(100), nullable=True)
    address = Column(Text, nullable=True)
    # lat/lng of the user's delivery address (used for ETA calculation)
    delivery_lat = Column(Float, nullable=True)
    delivery_lng = Column(Float, nullable=True)

    # Dietary constraints
    diet      = Column(String(20), default="nonveg", nullable=False)
    allergens = Column(Text, default="", nullable=False)
    # Default budget in rupees (0 = no limit)
    budget    = Column(Integer, default=0, nullable=False)

    updated_at = Column(DateTime(timezone=True), default=_now,
                        onupdate=_now, nullable=False)

    user = relationship("User", back_populates="profile")

    def get_allergen_list(self) -> list[str]:
        """Return allergens as a Python list."""
        if not self.allergens:
            return []
        return [a.strip() for a in self.allergens.split(",") if a.strip()]

    def set_allergen_list(self, allergens: list[str]):
        """Store a list of allergen strings as a comma-separated column."""
        self.allergens = ",".join(allergens)

    def __repr__(self):
        return f"<UserProfile user_id={self.user_id} diet={self.diet!r}>"


# ---------------------------------------------------------------------------
# Restaurant
# ---------------------------------------------------------------------------

class Restaurant(Base):
    """
    Mirrors the dataset restaurants.json exactly.
    The string id (R001–R120) is preserved as the primary key so that
    automated evaluation tests can reference restaurants by their dataset ID.
    """
    __tablename__ = "restaurants"

    id         = Column(String(10),  primary_key=True)   # e.g. "R001"
    name       = Column(String(255), nullable=False)
    city       = Column(String(100), nullable=False, index=True)
    cuisine    = Column(String(100), nullable=False, index=True)
    description = Column(Text,       nullable=True)
    lat        = Column(Float,       nullable=True)
    lng        = Column(Float,       nullable=True)
    rating     = Column(Float,       nullable=True)
    open_hours = Column(String(20),  nullable=True)   # e.g. "10:00-23:00"
    is_open    = Column(Boolean,     default=True, nullable=False)
    price_band = Column(Integer,     nullable=True)   # 1–4

    # One restaurant has many dishes
    dishes = relationship("Dish", back_populates="restaurant",
                          cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Restaurant id={self.id!r} name={self.name!r}>"


# ---------------------------------------------------------------------------
# Dish
# ---------------------------------------------------------------------------

class Dish(Base):
    """
    Mirrors the dataset dishes.json exactly.
    The string id (D0001–D3000) is preserved as the primary key.

    allergens — comma-separated list stored as text
                e.g. "gluten,dairy"
    veg_type  — one of: veg, egg, nonveg
    """
    __tablename__ = "dishes"

    id            = Column(String(10),  primary_key=True)   # e.g. "D0001"
    restaurant_id = Column(String(10),
                           ForeignKey("restaurants.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name          = Column(String(255), nullable=False)
    veg_type      = Column(String(10),  nullable=False, index=True)
    jain_friendly = Column(Boolean,     default=False, nullable=False)
    spice_level   = Column(Integer,     nullable=True)   # 1–5
    allergens     = Column(Text,        default="", nullable=False)
    price         = Column(Integer,     nullable=False)   # rupees
    prep_minutes  = Column(Integer,     nullable=True)
    rating        = Column(Float,       nullable=True)

    restaurant = relationship("Restaurant", back_populates="dishes")

    def get_allergen_list(self) -> list[str]:
        """Return allergens as a Python list."""
        if not self.allergens:
            return []
        return [a.strip() for a in self.allergens.split(",") if a.strip()]

    def set_allergen_list(self, allergens: list[str]):
        self.allergens = ",".join(allergens)

    def __repr__(self):
        return f"<Dish id={self.id!r} name={self.name!r} price={self.price}>"


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------

class Cart(Base):
    """
    One cart per user (enforced by unique constraint on user_id).
    Items are stored in cart_items.
    """
    __tablename__ = "carts"

    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                        unique=True, nullable=False, index=True)
    # All items in a single cart must come from the same restaurant.
    # This is enforced at the application layer.
    restaurant_id = Column(String(10),
                           ForeignKey("restaurants.id", ondelete="SET NULL"),
                           nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now,
                        onupdate=_now, nullable=False)

    user  = relationship("User", back_populates="cart")
    items = relationship("CartItem", back_populates="cart",
                         cascade="all, delete-orphan")
    restaurant = relationship("Restaurant")

    def __repr__(self):
        return f"<Cart id={self.id} user_id={self.user_id}>"


# ---------------------------------------------------------------------------
# CartItem
# ---------------------------------------------------------------------------

class CartItem(Base):
    """One row per distinct dish in a cart."""
    __tablename__ = "cart_items"

    id       = Column(Integer, primary_key=True, index=True)
    cart_id  = Column(Integer, ForeignKey("carts.id", ondelete="CASCADE"),
                      nullable=False, index=True)
    dish_id  = Column(String(10), ForeignKey("dishes.id", ondelete="RESTRICT"),
                      nullable=False)
    quantity = Column(Integer, default=1, nullable=False)

    # Each dish appears at most once per cart
    __table_args__ = (UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),)

    cart = relationship("Cart", back_populates="items")
    dish = relationship("Dish")

    def __repr__(self):
        return f"<CartItem cart={self.cart_id} dish={self.dish_id!r} qty={self.quantity}>"


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------

class Order(Base):
    """
    A placed order.

    Status lifecycle (enforced at app layer):
      PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED
    Cancellation is allowed before PREPARING.
    """
    __tablename__ = "orders"

    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"),
                        nullable=False, index=True)
    restaurant_id = Column(String(10),
                           ForeignKey("restaurants.id", ondelete="RESTRICT"),
                           nullable=False)
    status     = Column(String(30), default="PLACED", nullable=False, index=True)
    total      = Column(Integer,    nullable=False)   # rupees
    # Delivery address snapshot at order time
    delivery_address = Column(Text, nullable=True)
    delivery_lat     = Column(Float, nullable=True)
    delivery_lng     = Column(Float, nullable=True)

    created_at   = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at   = Column(DateTime(timezone=True), default=_now,
                          onupdate=_now, nullable=False)

    user       = relationship("User", back_populates="orders")
    restaurant = relationship("Restaurant")
    items      = relationship("OrderItem", back_populates="order",
                              cascade="all, delete-orphan")
    confirmation = relationship("OrderConfirmation", back_populates="order",
                                uselist=False)

    def __repr__(self):
        return f"<Order id={self.id} user={self.user_id} status={self.status!r}>"


# ---------------------------------------------------------------------------
# OrderItem
# ---------------------------------------------------------------------------

class OrderItem(Base):
    """
    Snapshot of a dish at order time.
    Stores price at the moment of ordering so historical orders aren't
    affected by future price changes.
    """
    __tablename__ = "order_items"

    id         = Column(Integer, primary_key=True, index=True)
    order_id   = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    dish_id    = Column(String(10), ForeignKey("dishes.id", ondelete="RESTRICT"),
                        nullable=False)
    dish_name  = Column(String(255), nullable=False)   # snapshot
    unit_price = Column(Integer,     nullable=False)   # snapshot (rupees)
    quantity   = Column(Integer,     nullable=False)

    order = relationship("Order", back_populates="items")
    dish  = relationship("Dish")

    def __repr__(self):
        return (f"<OrderItem order={self.order_id} dish={self.dish_id!r} "
                f"qty={self.quantity} price={self.unit_price}>")


# ---------------------------------------------------------------------------
# OrderConfirmation
# ---------------------------------------------------------------------------

class OrderConfirmation(Base):
    """
    Short-lived token produced by preview_order and consumed by place_order.

    Rules enforced by the application:
    - expires_at:  confirmation is invalid after this timestamp
    - is_used:     once consumed by place_order, cannot be reused
    - cart_hash:   SHA-256 of the cart contents at preview time;
                   if the cart changes before place_order, the hash won't match
    """
    __tablename__ = "order_confirmations"

    id           = Column(String(36), primary_key=True,
                          default=lambda: str(uuid.uuid4()))
    user_id      = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    # order_id is null until place_order succeeds
    order_id     = Column(Integer, ForeignKey("orders.id", ondelete="SET NULL"),
                          nullable=True, unique=True)
    cart_hash    = Column(String(64), nullable=False)   # SHA-256 hex digest
    total        = Column(Integer,    nullable=False)   # rupees
    expires_at   = Column(DateTime(timezone=True), nullable=False)
    is_used      = Column(Boolean, default=False, nullable=False)
    created_at   = Column(DateTime(timezone=True), default=_now, nullable=False)

    order = relationship("Order", back_populates="confirmation")

    def __repr__(self):
        return (f"<OrderConfirmation id={self.id!r} used={self.is_used} "
                f"expires={self.expires_at}>")
