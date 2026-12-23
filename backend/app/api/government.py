"""Public read-only API for the curated government service guides."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..services import government
from ..services.dispatch import DispatchError
from .deps import get_db

router = APIRouter(prefix="/api/government", tags=["government"])


@router.get("/services")
def list_government_services(db: Session = Depends(get_db)):
    services = government.list_services(db, active_only=True)
    return {
        "services": [government.serialize_service(service) for service in services],
        "disclaimer": government.GOVERNMENT_DISCLAIMER,
        "note": "Curated public-service guides, not an official government feed. Confirm details on the official portal.",
    }


@router.get("/services/{service_id}")
def get_government_service(service_id: str, db: Session = Depends(get_db)):
    service = government.get_service(db, service_id)
    if service is None or not service.active:
        raise DispatchError("service_not_found", "Government service guide not found", 404)
    return {
        "service": government.serialize_service(service),
        "disclaimer": government.GOVERNMENT_DISCLAIMER,
    }
