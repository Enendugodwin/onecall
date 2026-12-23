"""Health check endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import __version__
from .deps import get_ctx, get_db

router = APIRouter(tags=["health"])


def _health_payload(request: Request, db: Session) -> dict:
    ctx = get_ctx(request)
    settings = ctx.settings
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:  # pragma: no cover - defensive
        database = "error"
    return {
        "status": "ok" if database == "ok" else "degraded",
        "name": settings.app_name,
        "version": __version__,
        "environment": settings.environment,
        "database": database,
        "llm_mode": ctx.orchestrator.mode,
        "notifications_mode": ctx.sender.mode,
        "signature_validation": settings.signature_validation_active,
        "twilio_phone_configured": bool(settings.twilio_phone_number),
        "voice_number": settings.twilio_phone_number or None,
        "emergency_mode": "simulated",
        "provider_search": "postgis" if ctx.engine.dialect.name == "postgresql" else "haversine-python",
    }


@router.get("/api/health")
def api_health(request: Request, db: Session = Depends(get_db)) -> dict:
    return _health_payload(request, db)


@router.get("/healthz")
def healthz(request: Request, db: Session = Depends(get_db)) -> dict:
    return _health_payload(request, db)
