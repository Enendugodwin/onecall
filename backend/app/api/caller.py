"""Public caller endpoints: tracking, cancellation, service catalog."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..enums import (
    AccountStatus,
    BookingStatus,
    SERVICE_LABELS,
    TERMINAL_BOOKING_STATUSES,
    VerificationStatus,
)
from ..models import Booking, Provider, ProviderService
from ..services import dispatch
from ..services.audit import record_audit
from ..timeutil import isoformat_utc, utcnow
from .deps import get_ctx, get_db

router = APIRouter(prefix="/api/caller", tags=["caller"])

_CANCELLABLE = {
    BookingStatus.PENDING_CALLER_APPROVAL,
    BookingStatus.APPROVED,
    BookingStatus.OFFERED_TO_PROVIDER,
    BookingStatus.PROVIDER_ACCEPTED,
    BookingStatus.PROVIDER_EN_ROUTE,
    BookingStatus.PROVIDER_ARRIVED,
}


class CallerCancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


@router.get("/bookings/{booking_id}")
def track_booking(booking_id: str, db: Session = Depends(get_db)):
    booking = db.get(Booking, booking_id)
    if booking is None:
        from ..services.dispatch import DispatchError

        raise DispatchError("booking_not_found", "Booking not found", 404)
    data = dispatch.serialize_booking(db, booking, include_events=True, public=True)
    data["can_cancel"] = booking.status in _CANCELLABLE
    return data


@router.post("/bookings/{booking_id}/cancel")
def cancel_booking(
    booking_id: str,
    payload: CallerCancelRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ctx = get_ctx(request)
    booking = db.get(Booking, booking_id)
    if booking is None:
        from ..services.dispatch import DispatchError

        raise DispatchError("booking_not_found", "Booking not found", 404)
    if booking.status in TERMINAL_BOOKING_STATUSES:
        from ..services.dispatch import DispatchError

        raise DispatchError("booking_closed", f"Booking is already {booking.status}", 409)
    if booking.status not in _CANCELLABLE:
        from ..services.dispatch import DispatchError

        raise DispatchError("not_cancellable", "This booking can no longer be cancelled online", 409)
    booking = dispatch.cancel_booking(
        db,
        booking.id,
        actor="caller_web",
        reason=payload.reason or "cancelled by caller via tracking page",
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    record_audit(
        db,
        actor_type="caller",
        actor_id=f"tracking:{booking.id}",
        action="booking_cancelled_by_caller",
        resource_type="booking",
        resource_id=booking.id,
        details={"reason": payload.reason},
    )
    db.flush()
    data = dispatch.serialize_booking(db, booking, include_events=True, public=True)
    data["can_cancel"] = False
    return data


@router.get("/catalog")
def catalog(db: Session = Depends(get_db)):
    """Service categories and how many demo providers are currently available."""
    rows = db.execute(
        select(ProviderService.service_type, func.count(func.distinct(Provider.id)))
        .join(Provider, Provider.id == ProviderService.provider_id)
        .where(
            Provider.verification_status == VerificationStatus.VERIFIED,
            Provider.account_status == AccountStatus.ACTIVE,
            Provider.availability.is_(True),
        )
        .group_by(ProviderService.service_type)
    ).all()
    counts = {service_type: int(count) for service_type, count in rows}
    services = [
        {
            "service_type": service_type,
            "label": SERVICE_LABELS.get(service_type, service_type),
            "available_providers": counts.get(service_type, 0),
        }
        for service_type in ("mechanic", "towing", "electrician", "plumber", "technician")
    ]
    return {
        "services": services,
        "demo_notice": (
            "All providers, prices and arrival estimates in this environment are demonstration data. "
            "Emergency escalation is simulated."
        ),
        "generated_at": isoformat_utc(utcnow()),
    }
