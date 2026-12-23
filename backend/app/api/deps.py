"""FastAPI dependencies: app context, DB session, authentication, RBAC."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ..context import AppContext
from ..models import User
from ..security import AuthError, decode_token_from_header

_bearer = HTTPBearer(auto_error=False)


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_db(request: Request) -> Iterator[Session]:
    ctx: AppContext = request.app.state.ctx
    session = ctx.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
) -> User:
    payload = decode_token_from_header(credentials, ctx.settings.jwt_secret, ctx.settings.jwt_algorithm)
    user_id = payload.get("sub")
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise AuthError("User not found or inactive")
    return user


def require_roles(*roles: str) -> Callable[..., User]:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action",
            )
        return user

    return dependency


def require_provider(user: User = Depends(require_roles("provider"))) -> User:
    if not user.provider_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No provider is linked to this account")
    return user
