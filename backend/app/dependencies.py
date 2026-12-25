"""
dependencies.py — Reusable FastAPI dependencies.

The key dependency here is get_current_user, which:
  1. Reads the Authorization: Bearer <token> header.
  2. Decodes and validates the JWT.
  3. Loads the User row from the database.
  4. Returns the User, or raises HTTP 401 if anything is wrong.

Usage in a route:
    def my_route(current_user: User = Depends(get_current_user)):
        ...
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.auth import decode_access_token
from app.db import get_db
from app.models import User

# HTTPBearer reads the Authorization header and returns the raw token string.
# auto_error=False lets us return a clean 401 instead of FastAPI's default 403.
_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """
    FastAPI dependency — returns the authenticated User or raises HTTP 401.
    Use as: current_user: User = Depends(get_current_user)
    """
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    try:
        user_id = decode_access_token(credentials.credentials)
    except JWTError:
        raise unauthorized

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized

    return user
