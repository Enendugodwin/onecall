"""Provider portal API: scoped strictly to the authenticated provider."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..enums import OfferStatus
from ..models import Booking, Provider, ProviderOffer, User
from ..services import dispatch
from ..services.audit import record_audit
from ..services.providers import provider_to_dict
from ..timeutil import isoformat_utc, utcnow
from .deps import get_ctx, get_db, require_provider

router = APIRouter(prefix="/api/provider", tags=["provider"])


class AvailabilityUpdate(BaseModel):
    available: bool


class AcceptRequest(BaseModel):
    eta_minutes: int | None = Field(default=None, ge=5, le=240)
    note: str | None = Field(default=None, max_length=240)


class DeclineRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=240)


class JobStatusUpdate(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=240)


def _actor(user: User) -> str:
    return f"provider_user:{user.id}"


@router.get("/profile")
def get_profile(user: User = Depends(require_provider), db: Session = Depends(get_db)):
    provider = db.get(Provider, user.provider_id)
    return provider_to_dict(provider)


@router.patch("/availability")
def set_availability(
    payload: AvailabilityUpdate,
    request: Request,
    user: User = Depends(require_provider),
    db: Session = Depends(get_db),
):
    provider = db.get(Provider, user.provider_id)
    provider.availability = bool(payload.available)
    provider.available_since = utcnow() if payload.available else None
    provider.updated_at = utcnow()
    record_audit(
        db,
        actor_type="provider",
        actor_id=user.id,
        action="provider_availability_changed",
        resource_type="provider",
        resource_id=provider.id,
        details={"available": provider.availability},
    )
    get_ctx(request).emit(
        {
            "type": "provider.availability",
            "provider_id": provider.id,
            "available": provider.availability,
        }
    )
    db.flush()
    return {"provider_id": provider.id, "available": provider.availability}


@router.get("/offers")
def list_offers(
    include_history: bool = False,
    user: User = Depends(require_provider),
    db: Session = Depends(get_db),
):
    statement = (
        select(ProviderOffer)
        .where(ProviderOffer.provider_id == user.provider_id)
        .order_by(ProviderOffer.sent_at.desc())
        .limit(100)
    )
    offers = db.execute(statement).scalars().all()
    now = utcnow()
    result = []
    for offer in offers:
        if not include_history and offer.status != OfferStatus.SENT:
            continue
        booking = offer.booking
        data = dispatch.serialize_offer(offer)
        data["is_expired_locally"] = bool(offer.status == OfferStatus.SENT and offer.expires_at <= now)
        data["booking"] = {
            "id": booking.id,
            "reference": booking.reference,
            "status": booking.status,
            "service_type": booking.service_type,
            "service_label": dispatch.SERVICE_LABELS.get(booking.service_type, booking.service_type),
            "description": booking.description,
            "location_text": booking.location_text,
            "created_at": isoformat_utc(booking.created_at),
        }
        result.append(data)
    return {"offers": result}


@router.post("/offers/{offer_id}/accept")
def accept_offer(
    offer_id: str,
    payload: AcceptRequest,
    request: Request,
    user: User = Depends(require_provider),
    db: Session = Depends(get_db),
):
    ctx = get_ctx(request)
    booking = dispatch.accept_offer(
        db,
        offer_id,
        provider_id=user.provider_id,
        actor_user_id=user.id,
        eta_minutes=payload.eta_minutes,
        note=payload.note,
        timeout_seconds=ctx.settings.offer_timeout_seconds,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    record_audit(
        db,
        actor_type="provider",
        actor_id=user.id,
        action="offer_accepted",
        resource_type="booking",
        resource_id=booking.id,
        details={"offer_id": offer_id, "eta_minutes": booking.eta_minutes},
    )
    db.flush()
    return dispatch.serialize_booking(db, booking)


@router.post("/offers/{offer_id}/decline")
def decline_offer(
    offer_id: str,
    payload: DeclineRequest,
    request: Request,
    user: User = Depends(require_provider),
    db: Session = Depends(get_db),
):
    ctx = get_ctx(request)
    result = dispatch.decline_offer(
        db,
        offer_id,
        provider_id=user.provider_id,
        reason=payload.reason,
        actor_user_id=user.id,
        timeout_seconds=ctx.settings.offer_timeout_seconds,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    record_audit(
        db,
        actor_type="provider",
        actor_id=user.id,
        action="offer_declined",
        resource_type="booking",
        resource_id=result["booking"].id,
        details={"offer_id": offer_id, "reason": payload.reason},
    )
    db.flush()
    return {
        "offer": dispatch.serialize_offer(result["offer"]),
        "booking_status": result["booking"].status,
        "next_offer_id": result["next_offer"].id if result["next_offer"] else None,
    }


@router.get("/jobs")
def list_jobs(user: User = Depends(require_provider), db: Session = Depends(get_db)):
    statement = (
        select(Booking)
        .where(Booking.provider_id == user.provider_id)
        .order_by(Booking.created_at.desc())
        .limit(100)
    )
    bookings = db.execute(statement).scalars().all()
    return {"jobs": [dispatch.serialize_booking(db, b) for b in bookings]}


@router.post("/jobs/{booking_id}/status")
def update_job_status(
    booking_id: str,
    payload: JobStatusUpdate,
    request: Request,
    user: User = Depends(require_provider),
    db: Session = Depends(get_db),
):
    ctx = get_ctx(request)
    booking = dispatch.provider_update_booking_status(
        db,
        booking_id,
        provider_id=user.provider_id,
        new_status=payload.status,
        note=payload.note,
        actor_user_id=user.id,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    record_audit(
        db,
        actor_type="provider",
        actor_id=user.id,
        action="booking_status_updated",
        resource_type="booking",
        resource_id=booking.id,
        details={"status": payload.status, "note": payload.note},
    )
    db.flush()
    return dispatch.serialize_booking(db, booking)


__all__ = ["router"]
