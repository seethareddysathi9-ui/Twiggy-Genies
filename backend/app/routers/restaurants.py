"""
routers/restaurants.py — Restaurant search and menu endpoints.

GET /api/restaurants
GET /api/restaurants/{id}
GET /api/restaurants/{id}/menu
GET /api/dishes/{id}

Delivery ETA:
  ETA = prep_minutes + (haversine_km / 30) * 60
"""

import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Dish, Restaurant

router = APIRouter(
    prefix="/api",
    tags=["Restaurants & Menu"]
)


# ---------------------------------------------------------------------------
# City centre coordinates
# ---------------------------------------------------------------------------

CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


# ---------------------------------------------------------------------------
# Distance and ETA
# ---------------------------------------------------------------------------

def haversine_km(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float
) -> float:

    R = 6371.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)

    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1)
        * math.cos(phi2)
        * math.sin(dlambda / 2) ** 2
    )

    return R * 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a)
    )


def compute_eta(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float
) -> int:

    dist_km = haversine_km(
        rest_lat,
        rest_lng,
        user_lat,
        user_lng
    )

    travel_minutes = (dist_km / 30) * 60

    return round(prep_minutes + travel_minutes)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class RestaurantOut(BaseModel):

    id: str
    name: str
    city: str
    cuisine: str
    description: str | None
    lat: float | None
    lng: float | None
    rating: float | None
    open_hours: str | None
    is_open: bool
    price_band: int | None
    eta_minutes: int | None = None

    model_config = {
        "from_attributes": True
    }


class DishOut(BaseModel):

    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int | None
    allergens: list[str]
    price: int
    prep_minutes: int | None
    rating: float | None

    model_config = {
        "from_attributes": True
    }


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------

def _dish_out(dish: Dish) -> dict:

    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.get_allergen_list(),
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
    }


def _restaurant_out(
    r: Restaurant,
    eta: int | None = None
) -> dict:

    return {
        "id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "description": r.description,
        "lat": r.lat,
        "lng": r.lng,
        "rating": r.rating,
        "open_hours": r.open_hours,
        "is_open": r.is_open,
        "price_band": r.price_band,
        "eta_minutes": eta,
    }


# ---------------------------------------------------------------------------
# GET /api/restaurants
# ---------------------------------------------------------------------------

@router.get(
    "/restaurants",
    response_model=list[RestaurantOut]
)
def search_restaurants(

    city: Optional[str] = Query(
        None,
        description="Filter by city name"
    ),

    cuisine: Optional[str] = Query(
        None,
        description="Filter by cuisine type"
    ),

    name: Optional[str] = Query(
        None,
        description="Partial name search"
    ),

    veg_only: bool = Query(
        False,
        description="Only restaurants with veg dishes"
    ),

    min_rating: Optional[float] = Query(
        None,
        description="Minimum restaurant rating"
    ),

    max_price_band: Optional[int] = Query(
        None,
        description="Maximum price band (1-4)"
    ),

    max_eta: Optional[int] = Query(
        None,
        description="Maximum ETA in minutes"
    ),

    user_lat: Optional[float] = Query(
        None,
        description="User latitude for ETA"
    ),

    user_lng: Optional[float] = Query(
        None,
        description="User longitude for ETA"
    ),

    db: Session = Depends(get_db),
):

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

    # Filter vegetarian restaurants in the database.

    if veg_only:

        veg_rest_ids = (
            db.query(Dish.restaurant_id)
            .filter(Dish.veg_type == "veg")
            .distinct()
        )

        q = q.filter(
            Restaurant.id.in_(veg_rest_ids)
        )

    restaurants = (
        q.order_by(Restaurant.rating.desc()).all()
    )

    if not restaurants:
        return []

    # -------------------------------------------------------
    # OPTIMIZATION:
    # Fetch preparation times for all matching restaurants
    # in a single grouped database query.
    # -------------------------------------------------------

    restaurant_ids = [r.id for r in restaurants]

    prep_results = (
        db.query(
            Dish.restaurant_id,
            func.max(Dish.prep_minutes)
        )
        .filter(
            Dish.restaurant_id.in_(restaurant_ids)
        )
        .group_by(Dish.restaurant_id)
        .all()
    )

    # Convert database results into a dictionary.

    prep_map = {
        restaurant_id: max_prep
        for restaurant_id, max_prep in prep_results
    }

    # -------------------------------------------------------
    # Calculate ETA without additional database queries.
    # -------------------------------------------------------

    result = []

    for r in restaurants:

        eta = None

        if r.lat and r.lng:

            u_lat = user_lat
            u_lng = user_lng

            if u_lat is None or u_lng is None:

                u_lat, u_lng = CITY_CENTRES.get(
                    r.city,
                    (r.lat, r.lng)
                )

            # Default preparation time remains 30 minutes.

            max_prep = prep_map.get(r.id) or 30

            eta = compute_eta(
                max_prep,
                r.lat,
                r.lng,
                u_lat,
                u_lng
            )

        if (
            max_eta is not None
            and eta is not None
            and eta > max_eta
        ):
            continue

        result.append(
            _restaurant_out(r, eta)
        )

    return result


# ---------------------------------------------------------------------------
# GET /api/restaurants/{restaurant_id}
# ---------------------------------------------------------------------------

@router.get(
    "/restaurants/{restaurant_id}",
    response_model=RestaurantOut
)
def get_restaurant(

    restaurant_id: str,

    db: Session = Depends(get_db)
):

    r = db.get(Restaurant, restaurant_id)

    if not r:

        raise HTTPException(
            status_code=404,
            detail=f"Restaurant {restaurant_id!r} not found"
        )

    return _restaurant_out(r)


# ---------------------------------------------------------------------------
# GET /api/restaurants/{restaurant_id}/menu
# ---------------------------------------------------------------------------

@router.get(
    "/restaurants/{restaurant_id}/menu",
    response_model=list[DishOut]
)
def get_menu(

    restaurant_id: str,

    veg_type: Optional[str] = Query(
        None,
        description="veg | egg | nonveg"
    ),

    jain_only: bool = Query(
        False,
        description="Jain-friendly dishes only"
    ),

    max_price: Optional[int] = Query(
        None,
        description="Maximum dish price in rupees"
    ),

    max_spice: Optional[int] = Query(
        None,
        description="Maximum spice level (1-5)"
    ),

    db: Session = Depends(get_db)
):

    r = db.get(Restaurant, restaurant_id)

    if not r:

        raise HTTPException(
            status_code=404,
            detail=f"Restaurant {restaurant_id!r} not found"
        )

    q = db.query(Dish).filter(
        Dish.restaurant_id == restaurant_id
    )

    if veg_type:

        q = q.filter(
            Dish.veg_type == veg_type
        )

    if jain_only:

        q = q.filter(
            Dish.jain_friendly == True
        )

    if max_price is not None:

        q = q.filter(
            Dish.price <= max_price
        )

    if max_spice is not None:

        q = q.filter(
            Dish.spice_level <= max_spice
        )

    dishes = q.order_by(
        Dish.rating.desc()
    ).all()

    return [_dish_out(d) for d in dishes]


# ---------------------------------------------------------------------------
# GET /api/dishes/{dish_id}
# ---------------------------------------------------------------------------

@router.get(
    "/dishes/{dish_id}",
    response_model=DishOut
)
def get_dish(

    dish_id: str,

    db: Session = Depends(get_db)
):

    d = db.get(Dish, dish_id)

    if not d:

        raise HTTPException(
            status_code=404,
            detail=f"Dish {dish_id!r} not found"
        )

    return _dish_out(d)