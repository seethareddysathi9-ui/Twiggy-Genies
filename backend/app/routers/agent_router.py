
from fastapi import APIRouter, Header, HTTPException, Depends
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from app.agent import agent
from app.dependencies import get_current_user, get_db
from app.models import User, UserProfile


router = APIRouter(prefix="/api/agent", tags=["AI Agent"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


@router.post("/chat")
async def chat(
    request: ChatRequest,
    authorization: str = Header(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Bearer token required"
        )

    profile = (
        db.query(UserProfile)
        .filter(UserProfile.user_id == current_user.id)
        .first()
    )

    profile_data = {
        "city": profile.city if profile else None,
        "diet": profile.diet if profile else None,
        "allergens": (
            profile.get_allergen_list() if profile else []
        ),
        "budget": profile.budget if profile else 0
    }

    result = await agent.handle_message(
        request.message,
        authorization,
        profile_data
    )

    return result
