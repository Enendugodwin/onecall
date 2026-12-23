"""Login and identity endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import User
from ..security import create_access_token, verify_password
from ..services.audit import record_audit
from .deps import get_ctx, get_current_user, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "display_name": user.display_name,
        "provider_id": user.provider_id,
        "is_active": user.is_active,
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ctx = get_ctx(request)
    email = payload.email.strip().lower()
    user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_audit(
            db,
            actor_type="anonymous",
            actor_id=email[:120],
            action="login_failed",
            resource_type="user",
            ip=request.client.host if request.client else None,
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    token = create_access_token(
        subject=user.id,
        role=user.role,
        provider_id=user.provider_id,
        secret=ctx.settings.jwt_secret,
        algorithm=ctx.settings.jwt_algorithm,
        expires_minutes=ctx.settings.access_token_expire_minutes,
    )
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="login_succeeded",
        resource_type="user",
        resource_id=user.id,
        ip=request.client.host if request.client else None,
    )
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return serialize_user(user)
