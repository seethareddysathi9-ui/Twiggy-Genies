"""
routers/auth.py — Authentication endpoints.

POST /api/auth/register   — create a new user account
POST /api/auth/login      — login and receive a JWT token
POST /api/eval/token      — create a fresh eval user and return a bearer token
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy.orm import Session

from app.auth import create_access_token, hash_password, verify_password
from app.db import get_db
from app.models import User, UserProfile

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def password_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    token: str
    token_type: str = "bearer"


class EvalTokenRequest(BaseModel):
    diet: str
    allergens: list[str] = []
    city: str
    budget: int = 0

    @field_validator("diet")
    @classmethod
    def diet_valid(cls, v: str) -> str:
        allowed = {"veg", "jain", "eggetarian", "nonveg"}
        if v not in allowed:
            raise ValueError(f"diet must be one of {sorted(allowed)}")
        return v


# ---------------------------------------------------------------------------
# POST /api/auth/register
# ---------------------------------------------------------------------------

@router.post(
    "/api/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    # Reject duplicate email
    existing = db.query(User).filter(User.email == body.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=body.email,
        hashed_password=hash_password(body.password),
    )
    db.add(user)
    db.flush()  # get user.id before creating profile

    # Create a blank profile automatically on registration
    profile = UserProfile(user_id=user.id)
    db.add(profile)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id)
    return TokenResponse(token=token)


# ---------------------------------------------------------------------------
# POST /api/auth/login
# ---------------------------------------------------------------------------

@router.post(
    "/api/auth/login",
    response_model=TokenResponse,
    summary="Login and receive a JWT token",
)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()

    # Use the same error message whether the email or password is wrong —
    # this prevents email enumeration attacks.
    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    token = create_access_token(user.id)
    return TokenResponse(token=token)


# ---------------------------------------------------------------------------
# POST /api/eval/token  — required by the evaluation system
# ---------------------------------------------------------------------------

@router.post(
    "/api/eval/token",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fresh evaluation user and return a bearer token",
)
def eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)):
    """
    Creates a brand-new user each time it is called (using a random email so
    there are no collisions between evaluation runs).  The returned token is a
    standard JWT and works as the bearer token for all protected endpoints and
    the future MCP server.
    """
    # Generate a unique throwaway email for this eval run
    random_suffix = uuid.uuid4().hex[:12]
    email = f"eval_{random_suffix}@twiggy-eval.internal"

    user = User(
        email=email,
        hashed_password=hash_password(uuid.uuid4().hex),  # random, unusable password
    )
    db.add(user)
    db.flush()

    profile = UserProfile(
        user_id=user.id,
        diet=body.diet,
        city=body.city,
        budget=body.budget,
    )
    profile.set_allergen_list(body.allergens)
    db.add(profile)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id)
    return TokenResponse(token=token)
