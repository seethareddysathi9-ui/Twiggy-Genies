"""
routers/profile.py — User profile endpoints.

GET  /api/profile         — retrieve the authenticated user's profile
PATCH /api/profile        — update the authenticated user's profile

All endpoints require a valid Bearer token.
A user can only access and modify their own profile.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user
from app.models import User, UserProfile

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class ProfileResponse(BaseModel):
    user_id: int
    email: str
    name: str | None
    phone: str | None
    city: str | None
    address: str | None
    delivery_lat: float | None
    delivery_lng: float | None
    diet: str
    allergens: list[str]
    budget: int

    model_config = {"from_attributes": True}


class ProfileUpdateRequest(BaseModel):
    """All fields are optional — only supplied fields are updated."""
    name:         str | None = None
    phone:        str | None = None
    city:         str | None = None
    address:      str | None = None
    delivery_lat: float | None = None
    delivery_lng: float | None = None
    diet:         str | None = None
    allergens:    list[str] | None = None
    budget:       int | None = None


# ---------------------------------------------------------------------------
# Helper — build ProfileResponse from User + UserProfile rows
# ---------------------------------------------------------------------------

def _build_response(user: User, profile: UserProfile) -> dict:
    return {
        "user_id":      user.id,
        "email":        user.email,
        "name":         profile.name,
        "phone":        profile.phone,
        "city":         profile.city,
        "address":      profile.address,
        "delivery_lat": profile.delivery_lat,
        "delivery_lng": profile.delivery_lng,
        "diet":         profile.diet,
        "allergens":    profile.get_allergen_list(),
        "budget":       profile.budget,
    }


# ---------------------------------------------------------------------------
# GET /api/profile
# ---------------------------------------------------------------------------

@router.get(
    "/api/profile",
    response_model=ProfileResponse,
    summary="Get the authenticated user's profile",
)
def get_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")
    return _build_response(current_user, profile)


# ---------------------------------------------------------------------------
# PATCH /api/profile
# ---------------------------------------------------------------------------

VALID_DIETS = {"veg", "jain", "eggetarian", "nonveg"}


@router.patch(
    "/api/profile",
    response_model=ProfileResponse,
    summary="Update the authenticated user's profile",
)
def update_profile(
    body: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")

    # Validate diet if provided
    if body.diet is not None and body.diet not in VALID_DIETS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"diet must be one of {sorted(VALID_DIETS)}",
        )

    # Apply only the fields that were actually sent
    if body.name         is not None: profile.name         = body.name
    if body.phone        is not None: profile.phone        = body.phone
    if body.city         is not None: profile.city         = body.city
    if body.address      is not None: profile.address      = body.address
    if body.delivery_lat is not None: profile.delivery_lat = body.delivery_lat
    if body.delivery_lng is not None: profile.delivery_lng = body.delivery_lng
    if body.diet         is not None: profile.diet         = body.diet
    if body.allergens    is not None: profile.set_allergen_list(body.allergens)
    if body.budget       is not None: profile.budget       = body.budget

    db.commit()
    db.refresh(profile)
    return _build_response(current_user, profile)
