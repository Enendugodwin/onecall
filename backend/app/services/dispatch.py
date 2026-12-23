"""Deterministic booking, dispatch and tracking engine.

Nothing in this module trusts the LLM: caller approval, offer acceptance,
timeouts, fallback and status transitions are all enforced here and recorded
as immutable ``dispatch_events``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..enums import (
    ACTIVE_BOOKING_STATUSES,
    ApprovalStatus,
    BOOKING_STATUS_LABELS,
    BookingStatus,
    OfferStatus,
    QuoteStatus,
    SERVICE_CATEGORY_MAP,
    SERVICE_LABELS,
    ServiceRequestStatus,
    TERMINAL_BOOKING_STATUSES,
    Urgency,
)
from ..models import (
    Booking,
    Caller as CallerModel,
    DispatchEvent,
    Provider,
    ProviderOffer,
    Quote,
    ServiceRequest,
)
from ..timeutil import isoformat_utc, utcnow
from . import notifications as notif
from .notifications import NotificationSender, format_money
from .providers import ProviderMatch, search_providers


class DispatchError(Exception):
    """Domain error with a stable machine-readable code."""

    def __init__(self, code: str, message: str, http_status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    BookingStatus.DRAFT: {BookingStatus.PENDING_CALLER_APPROVAL, BookingStatus.CANCELLED},
    BookingStatus.PENDING_CALLER_APPROVAL: {
        BookingStatus.APPROVED,
        BookingStatus.REJECTED,
        BookingStatus.CANCELLED,
        BookingStatus.EXPIRED,
    },
    BookingStatus.APPROVED: {BookingStatus.OFFERED_TO_PROVIDER, BookingStatus.CANCELLED},
    BookingStatus.OFFERED_TO_PROVIDER: {
        BookingStatus.PROVIDER_ACCEPTED,
        BookingStatus.CANCELLED,
        BookingStatus.EXPIRED,
    },
    BookingStatus.PROVIDER_ACCEPTED: {BookingStatus.PROVIDER_EN_ROUTE, BookingStatus.CANCELLED},
    BookingStatus.PROVIDER_EN_ROUTE: {BookingStatus.PROVIDER_ARRIVED, BookingStatus.CANCELLED},
    BookingStatus.PROVIDER_ARRIVED: {BookingStatus.IN_PROGRESS, BookingStatus.CANCELLED},
    BookingStatus.IN_PROGRESS: {BookingStatus.COMPLETED, BookingStatus.CANCELLED},
    BookingStatus.COMPLETED: set(),
    BookingStatus.CANCELLED: set(),
    BookingStatus.REJECTED: set(),
    BookingStatus.EXPIRED: set(),
}

PROVIDER_ALLOWED_STATUSES: tuple[str, ...] = (
    BookingStatus.PROVIDER_EN_ROUTE,
    BookingStatus.PROVIDER_ARRIVED,
    BookingStatus.IN_PROGRESS,
    BookingStatus.COMPLETED,
)


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, set())


# ---------------------------------------------------------------------------
# Dispatch events (immutable)
# ---------------------------------------------------------------------------
def record_dispatch_event(
    db: Session,
    *,
    event_type: str,
    booking_id: str | None = None,
    service_request_id: str | None = None,
    emergency_incident_id: str | None = None,
    call_route_id: str | None = None,
    actor: str = "system",
    message: str = "",
    payload: dict[str, Any] | None = None,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> DispatchEvent:
    event = DispatchEvent(
        booking_id=booking_id,
        service_request_id=service_request_id,
        emergency_incident_id=emergency_incident_id,
        call_route_id=call_route_id,
        event_type=event_type,
        actor=actor,
        message=message,
        payload=payload or {},
    )
    db.add(event)
    db.flush()
    if emit is not None:
        try:
            emit(
                {
                    "type": "dispatch_event",
                    "event_id": event.id,
                    "event_type": event_type,
                    "booking_id": booking_id,
                    "service_request_id": service_request_id,
                    "emergency_incident_id": emergency_incident_id,
                    "call_route_id": call_route_id,
                    "provider_id": (payload or {}).get("provider_id"),
                    "message": message,
                    "created_at": isoformat_utc(event.created_at),
                }
            )
        except Exception:  # pragma: no cover - live updates must never break dispatch
            pass
    return event


def transition_booking(
    db: Session,
    booking: Booking,
    new_status: str,
    *,
    actor: str = "system",
    event_type: str | None = None,
    message: str = "",
    payload: dict[str, Any] | None = None,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> Booking:
    current = booking.status
    if not can_transition(current, new_status):
        raise DispatchError(
            "invalid_transition",
            f"Booking cannot move from {current} to {new_status}",
        )
    booking.status = new_status
    booking.updated_at = utcnow()
    event_payload = {"from": current, "to": new_status, **(payload or {})}
    record_dispatch_event(
        db,
        event_type=event_type or f"booking_{new_status.lower()}",
        booking_id=booking.id,
        service_request_id=booking.service_request_id,
        actor=actor,
        message=message or f"{BOOKING_STATUS_LABELS.get(current, current)} -> {BOOKING_STATUS_LABELS.get(new_status, new_status)}",
        payload=event_payload,
        emit=emit,
    )
    return booking


# ---------------------------------------------------------------------------
# Service requests & quotes
# ---------------------------------------------------------------------------
def create_service_request(
    db: Session,
    *,
    caller_id: str,
    service_type: str,
    description: str = "",
    location_text: str = "",
    lat: float | None = None,
    lon: float | None = None,
    call_id: str | None = None,
    category: str | None = None,
    urgency: str = Urgency.NORMAL,
    idempotency_key: str | None = None,
) -> ServiceRequest:
    if service_type not in SERVICE_CATEGORY_MAP:
        raise DispatchError("unknown_service_type", f"Unsupported service type: {service_type}", 422)
    if idempotency_key:
        existing = db.execute(
            select(ServiceRequest).where(ServiceRequest.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing
    request = ServiceRequest(
        caller_id=caller_id,
        call_id=call_id,
        category=category or SERVICE_CATEGORY_MAP[service_type],
        service_type=service_type,
        description=description,
        location_text=location_text,
        lat=lat,
        lon=lon,
        urgency=str(urgency),
        status=ServiceRequestStatus.OPEN,
        approval_status=ApprovalStatus.PENDING,
        idempotency_key=idempotency_key,
    )
    db.add(request)
    db.flush()
    record_dispatch_event(
        db,
        event_type="service_request_created",
        service_request_id=request.id,
        actor="caller",
        message=f"Service request created for {SERVICE_LABELS.get(service_type, service_type)}",
        payload={"service_type": service_type, "location_text": location_text},
    )
    return request


def prepare_quote(db: Session, service_request: ServiceRequest, candidate: ProviderMatch) -> Quote:
    quote = Quote(
        service_request_id=service_request.id,
        provider_id=candidate.provider_id,
        amount_minor=candidate.amount_minor,
        currency=candidate.currency,
        eta_minutes=candidate.eta_minutes,
        quote_method=candidate.quote_method,
        notes="Demo data. Indicative price, confirmed by the provider on acceptance.",
        status=QuoteStatus.PENDING,
    )
    db.add(quote)
    db.flush()
    if service_request.status == ServiceRequestStatus.OPEN:
        service_request.status = ServiceRequestStatus.MATCHED
        service_request.updated_at = utcnow()
    return quote


def record_caller_approval(
    db: Session,
    service_request: ServiceRequest,
    *,
    approved: bool,
    provider_id: str | None = None,
    amount_minor: int | None = None,
    currency: str | None = None,
    eta_minutes: int | None = None,
    actor: str = "caller",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> ServiceRequest:
    if service_request.status in (ServiceRequestStatus.CANCELLED, ServiceRequestStatus.BOOKED):
        raise DispatchError("request_closed", "This service request is already closed or booked")
    if approved:
        if not provider_id or amount_minor is None:
            raise DispatchError(
                "approval_incomplete",
                "Caller approval requires a provider and an explicit quoted amount",
                422,
            )
        service_request.approval_status = ApprovalStatus.APPROVED
        service_request.approved_provider_id = provider_id
        service_request.approved_amount_minor = int(amount_minor)
        service_request.approved_currency = currency or "NGN"
        service_request.approved_eta_minutes = eta_minutes
        service_request.approved_at = utcnow()
        record_dispatch_event(
            db,
            event_type="caller_approved",
            service_request_id=service_request.id,
            actor=actor,
            message="Caller explicitly approved the quote",
            payload={
                "provider_id": provider_id,
                "amount_minor": int(amount_minor),
                "currency": currency or "NGN",
            },
            emit=emit,
        )
    else:
        service_request.approval_status = ApprovalStatus.DECLINED
        service_request.status = ServiceRequestStatus.CANCELLED
        record_dispatch_event(
            db,
            event_type="caller_declined",
            service_request_id=service_request.id,
            actor=actor,
            message="Caller declined the quote",
            payload={"provider_id": provider_id},
            emit=emit,
        )
    service_request.updated_at = utcnow()
    db.flush()
    return service_request


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------
def _issue_offer(
    db: Session,
    booking: Booking,
    candidate: ProviderMatch,
    *,
    sequence: int,
    timeout_seconds: int,
    actor: str,
    emit: Callable[[dict[str, Any]], None] | None,
    event_type: str = "offer_sent",
) -> ProviderOffer:
    now = utcnow()
    offer = ProviderOffer(
        booking_id=booking.id,
        provider_id=candidate.provider_id,
        sequence=sequence,
        status=OfferStatus.SENT,
        amount_minor=candidate.amount_minor,
        currency=candidate.currency,
        eta_minutes=candidate.eta_minutes,
        sent_at=now,
        expires_at=now + timedelta(seconds=timeout_seconds),
    )
    db.add(offer)
    booking.provider_id = candidate.provider_id
    booking.amount_minor = candidate.amount_minor
    booking.currency = candidate.currency
    booking.eta_minutes = candidate.eta_minutes
    booking.updated_at = now
    db.flush()
    record_dispatch_event(
        db,
        event_type=event_type,
        booking_id=booking.id,
        service_request_id=booking.service_request_id,
        actor=actor,
        message=f"Offer #{sequence} sent to {candidate.business_name} (expires in {timeout_seconds}s)",
        payload={
            "offer_id": offer.id,
            "provider_id": candidate.provider_id,
            "provider_name": candidate.business_name,
            "sequence": sequence,
            "expires_at": isoformat_utc(offer.expires_at),
            "amount_minor": offer.amount_minor,
            "currency": offer.currency,
        },
        emit=emit,
    )
    return offer


def send_provider_offer(
    db: Session,
    *,
    service_request: ServiceRequest,
    candidate: ProviderMatch,
    actor: str = "caller",
    idempotency_key: str | None = None,
    timeout_seconds: int = 45,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[Booking, ProviderOffer | None]:
    """Create the booking for an approved request and send the first offer.

    Idempotent: calling again for the same service request returns the existing
    booking instead of creating a duplicate.
    """
    if service_request.approval_status != ApprovalStatus.APPROVED:
        raise DispatchError(
            "caller_approval_required",
            "A non-emergency booking cannot be submitted without explicit caller approval",
        )
    if service_request.approved_provider_id != candidate.provider_id:
        raise DispatchError(
            "approval_mismatch",
            "The provider does not match the provider the caller approved",
        )
    if (
        service_request.approved_amount_minor is not None
        and int(service_request.approved_amount_minor) != int(candidate.amount_minor)
    ):
        raise DispatchError(
            "approval_mismatch",
            "The quoted amount does not match the amount the caller approved",
        )

    existing = db.execute(
        select(Booking).where(Booking.service_request_id == service_request.id)
    ).scalars().first()
    if existing is not None:
        latest_offer = db.execute(
            select(ProviderOffer)
            .where(ProviderOffer.booking_id == existing.id)
            .order_by(ProviderOffer.sequence.desc())
        ).scalars().first()
        return existing, latest_offer

    if idempotency_key:
        existing_by_key = db.execute(
            select(Booking).where(Booking.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing_by_key is not None:
            return existing_by_key, None

    booking = Booking(
        service_request_id=service_request.id,
        caller_id=service_request.caller_id,
        status=BookingStatus.DRAFT,
        service_type=service_request.service_type,
        description=service_request.description,
        location_text=service_request.location_text,
        lat=service_request.lat,
        lon=service_request.lon,
        amount_minor=candidate.amount_minor,
        currency=candidate.currency,
        eta_minutes=candidate.eta_minutes,
        idempotency_key=idempotency_key,
    )
    db.add(booking)
    db.flush()
    record_dispatch_event(
        db,
        event_type="booking_created",
        booking_id=booking.id,
        service_request_id=service_request.id,
        actor=actor,
        message=f"Booking {booking.reference} created",
        payload={"reference": booking.reference, "provider_id": candidate.provider_id},
        emit=emit,
    )
    transition_booking(db, booking, BookingStatus.PENDING_CALLER_APPROVAL, actor=actor, emit=emit)
    booking.approved_at = utcnow()
    transition_booking(
        db,
        booking,
        BookingStatus.APPROVED,
        actor=actor,
        event_type="booking_approved",
        message="Caller approval recorded; booking approved",
        payload={"provider_id": candidate.provider_id, "amount_minor": candidate.amount_minor},
        emit=emit,
    )

    quote = Quote(
        service_request_id=service_request.id,
        provider_id=candidate.provider_id,
        amount_minor=candidate.amount_minor,
        currency=candidate.currency,
        eta_minutes=candidate.eta_minutes,
        quote_method=candidate.quote_method,
        notes="Approved by caller during the call.",
        status=QuoteStatus.APPROVED,
    )
    db.add(quote)
    db.flush()
    booking.quote_id = quote.id

    transition_booking(
        db,
        booking,
        BookingStatus.OFFERED_TO_PROVIDER,
        actor=actor,
        event_type="booking_offered",
        message="Booking approved and sent to provider",
        payload={"provider_id": candidate.provider_id},
        emit=emit,
    )
    offer = _issue_offer(
        db,
        booking,
        candidate,
        sequence=1,
        timeout_seconds=timeout_seconds,
        actor=actor,
        emit=emit,
    )
    service_request.status = ServiceRequestStatus.MATCHED
    service_request.updated_at = utcnow()
    db.flush()
    return booking, offer


def _open_offer(db: Session, offer_id: str) -> tuple[ProviderOffer, Booking]:
    offer = db.get(ProviderOffer, offer_id)
    if offer is None:
        raise DispatchError("offer_not_found", "Offer not found", 404)
    booking = db.get(Booking, offer.booking_id)
    if booking is None:  # pragma: no cover - FK guarantees
        raise DispatchError("booking_not_found", "Booking not found", 404)
    return offer, booking


def offer_next_provider(
    db: Session,
    booking: Booking,
    *,
    triggered_by: str = "timeout",
    previous_provider_id: str | None = None,
    timeout_seconds: int = 45,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
) -> ProviderOffer | None:
    """Offer the booking to the next best provider, or expire it if none remain."""
    if booking.status != BookingStatus.OFFERED_TO_PROVIDER:
        return None
    # Query the database rather than the possibly-stale ``booking.offers``
    # relationship: offers added earlier in this session may not be reflected.
    offered_ids = list(
        db.execute(
            select(ProviderOffer.provider_id).where(ProviderOffer.booking_id == booking.id)
        ).scalars().all()
    )
    candidates = search_providers(
        db,
        booking.service_type,
        booking.lat,
        booking.lon,
        limit=5,
        exclude_provider_ids=offered_ids,
    )
    if not candidates:
        transition_booking(
            db,
            booking,
            BookingStatus.EXPIRED,
            actor=actor,
            event_type="no_provider_available",
            message="All suitable providers declined or timed out; no provider available",
            payload={"triggered_by": triggered_by, "previous_provider_id": previous_provider_id},
            emit=emit,
        )
        request = db.get(ServiceRequest, booking.service_request_id)
        if request is not None:
            request.status = ServiceRequestStatus.ESCALATED
            request.updated_at = utcnow()
        if sender is not None:
            caller = db.get(CallerModel, booking.caller_id)
            if caller is not None:
                notif.send_notification(
                    db,
                    sender,
                    to=caller.phone,
                    body=notif.no_provider_message(reference=booking.reference),
                    booking_id=booking.id,
                )
        db.flush()
        return None

    candidate = candidates[0]
    sequence = len(offered_ids) + 1
    offer = _issue_offer(
        db,
        booking,
        candidate,
        sequence=sequence,
        timeout_seconds=timeout_seconds,
        actor=actor,
        emit=emit,
        event_type="fallback_offer_sent",
    )
    record_dispatch_event(
        db,
        event_type="fallback_started",
        booking_id=booking.id,
        service_request_id=booking.service_request_id,
        actor=actor,
        message=f"Falling back to another provider after {triggered_by}",
        payload={
            "triggered_by": triggered_by,
            "previous_provider_id": previous_provider_id,
            "provider_id": candidate.provider_id,
        },
        emit=emit,
    )
    if sender is not None and triggered_by == "declined":
        caller = db.get(CallerModel, booking.caller_id)
        previous = db.get(Provider, previous_provider_id) if previous_provider_id else None
        if caller is not None:
            notif.send_notification(
                db,
                sender,
                to=caller.phone,
                body=notif.fallback_offer_message(
                    reference=booking.reference,
                    previous_provider=previous.business_name if previous else "The first provider",
                    next_provider=candidate.business_name,
                ),
                booking_id=booking.id,
            )
    db.flush()
    return offer


def accept_offer(
    db: Session,
    offer_id: str,
    *,
    provider_id: str,
    actor_user_id: str | None = None,
    eta_minutes: int | None = None,
    note: str | None = None,
    timeout_seconds: int = 45,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
) -> Booking:
    """Record provider acceptance. This database event is the ONLY source of truth."""
    offer, booking = _open_offer(db, offer_id)
    if offer.provider_id != provider_id:
        raise DispatchError("forbidden", "This offer belongs to another provider", 403)
    if offer.status != OfferStatus.SENT:
        raise DispatchError("offer_not_open", f"Offer is already {offer.status}", 409)
    now = utcnow()
    if offer.expires_at <= now:
        offer.status = OfferStatus.EXPIRED
        offer.responded_at = now
        offer.response_note = "expired before acceptance"
        record_dispatch_event(
            db,
            event_type="offer_expired",
            booking_id=booking.id,
            service_request_id=booking.service_request_id,
            actor="system",
            message="Offer expired before the provider responded",
            payload={"offer_id": offer.id, "provider_id": offer.provider_id},
            emit=emit,
        )
        db.flush()
        raise DispatchError("offer_expired", "This offer has expired", 409)
    if booking.status != BookingStatus.OFFERED_TO_PROVIDER:
        raise DispatchError("booking_not_open", f"Booking is {booking.status}", 409)

    eta = eta_minutes if eta_minutes is not None else offer.eta_minutes
    offer.status = OfferStatus.ACCEPTED
    offer.responded_at = now
    offer.eta_minutes = eta
    offer.response_note = note

    transition_booking(
        db,
        booking,
        BookingStatus.PROVIDER_ACCEPTED,
        actor=f"provider:{provider_id}",
        event_type="provider_accepted",
        message=f"Provider accepted the booking; estimated arrival {eta} minutes",
        payload={
            "offer_id": offer.id,
            "provider_id": offer.provider_id,
            "provider_name": offer.provider.business_name,
            "eta_minutes": eta,
            "actor_user_id": actor_user_id,
        },
        emit=emit,
    )
    booking.accepted_at = now
    booking.eta_minutes = eta
    request = db.get(ServiceRequest, booking.service_request_id)
    if request is not None:
        request.status = ServiceRequestStatus.BOOKED
        request.updated_at = now

    if sender is not None:
        caller = db.get(CallerModel, booking.caller_id)
        if caller is not None:
            notif.send_notification(
                db,
                sender,
                to=caller.phone,
                body=notif.provider_accepted_message(
                    reference=booking.reference,
                    provider_name=offer.provider.business_name,
                    eta_minutes=eta,
                    amount_minor=booking.amount_minor,
                    currency=booking.currency,
                    public_base_url=public_base_url,
                    booking_id=booking.id,
                ),
                booking_id=booking.id,
            )
    db.flush()
    return booking


def decline_offer(
    db: Session,
    offer_id: str,
    *,
    provider_id: str,
    reason: str | None = None,
    actor_user_id: str | None = None,
    timeout_seconds: int = 45,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
) -> dict[str, Any]:
    offer, booking = _open_offer(db, offer_id)
    if offer.provider_id != provider_id:
        raise DispatchError("forbidden", "This offer belongs to another provider", 403)
    if offer.status != OfferStatus.SENT:
        raise DispatchError("offer_not_open", f"Offer is already {offer.status}", 409)

    offer.status = OfferStatus.DECLINED
    offer.responded_at = utcnow()
    offer.response_note = (reason or "declined")[:240]
    record_dispatch_event(
        db,
        event_type="provider_declined",
        booking_id=booking.id,
        service_request_id=booking.service_request_id,
        actor=f"provider:{provider_id}",
        message=f"Provider declined the offer: {offer.response_note}",
        payload={
            "offer_id": offer.id,
            "provider_id": provider_id,
            "reason": offer.response_note,
            "actor_user_id": actor_user_id,
        },
        emit=emit,
    )
    db.flush()
    next_offer = offer_next_provider(
        db,
        booking,
        triggered_by="declined",
        previous_provider_id=provider_id,
        timeout_seconds=timeout_seconds,
        actor=f"provider:{provider_id}",
        emit=emit,
        sender=sender,
        public_base_url=public_base_url,
    )
    db.flush()
    return {"offer": offer, "next_offer": next_offer, "booking": booking}


def expire_overdue_offers(
    db: Session,
    *,
    now: datetime | None = None,
    timeout_seconds: int = 45,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
) -> list[dict[str, Any]]:
    """Expire offers whose acceptance window has passed and fall back."""
    moment = now or utcnow()
    overdue = db.execute(
        select(ProviderOffer)
        .where(ProviderOffer.status == OfferStatus.SENT, ProviderOffer.expires_at <= moment)
        .order_by(ProviderOffer.sent_at.asc())
    ).scalars().all()
    results: list[dict[str, Any]] = []
    for offer in overdue:
        booking = db.get(Booking, offer.booking_id)
        if booking is None:  # pragma: no cover
            continue
        offer.status = OfferStatus.EXPIRED
        offer.responded_at = moment
        offer.response_note = "timed out"
        record_dispatch_event(
            db,
            event_type="offer_expired",
            booking_id=booking.id,
            service_request_id=booking.service_request_id,
            actor="system",
            message="Provider did not respond before the offer expired",
            payload={"offer_id": offer.id, "provider_id": offer.provider_id},
            emit=emit,
        )
        db.flush()
        next_offer = offer_next_provider(
            db,
            booking,
            triggered_by="timeout",
            previous_provider_id=offer.provider_id,
            timeout_seconds=timeout_seconds,
            actor="system",
            emit=emit,
            sender=sender,
            public_base_url=public_base_url,
        )
        results.append(
            {
                "offer_id": offer.id,
                "booking_id": booking.id,
                "next_offer_id": next_offer.id if next_offer else None,
                "booking_status": booking.status,
            }
        )
    db.flush()
    return results


# ---------------------------------------------------------------------------
# Booking lifecycle updates
# ---------------------------------------------------------------------------
def _load_booking(db: Session, booking_id: str) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise DispatchError("booking_not_found", "Booking not found", 404)
    return booking


def provider_update_booking_status(
    db: Session,
    booking_id: str,
    *,
    provider_id: str,
    new_status: str,
    note: str | None = None,
    timeout_seconds: int = 45,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
    actor_user_id: str | None = None,
) -> Booking:
    booking = _load_booking(db, booking_id)
    if booking.provider_id != provider_id:
        raise DispatchError("forbidden", "This booking belongs to another provider", 403)
    if new_status not in PROVIDER_ALLOWED_STATUSES:
        raise DispatchError(
            "invalid_status",
            f"Providers may only set: {', '.join(PROVIDER_ALLOWED_STATUSES)}",
            422,
        )
    transition_booking(
        db,
        booking,
        new_status,
        actor=f"provider:{provider_id}",
        event_type=f"booking_{new_status.lower()}",
        message=note or f"Provider marked booking as {BOOKING_STATUS_LABELS.get(new_status, new_status)}",
        payload={"provider_id": provider_id, "actor_user_id": actor_user_id, "note": note},
        emit=emit,
    )
    provider = db.get(Provider, provider_id)
    caller = db.get(CallerModel, booking.caller_id)
    if new_status == BookingStatus.COMPLETED:
        booking.completed_at = utcnow()
        if provider is not None:
            provider.completed_jobs += 1
        if sender is not None and caller is not None and provider is not None:
            notif.send_notification(
                db,
                sender,
                to=caller.phone,
                body=notif.completion_message(reference=booking.reference, provider_name=provider.business_name),
                booking_id=booking.id,
            )
    db.flush()
    return booking


def cancel_booking(
    db: Session,
    booking_id: str,
    *,
    actor: str = "caller",
    reason: str | None = None,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sender: NotificationSender | None = None,
    public_base_url: str = "http://localhost:8000",
) -> Booking:
    booking = _load_booking(db, booking_id)
    if booking.status in TERMINAL_BOOKING_STATUSES:
        raise DispatchError("booking_closed", f"Booking is already {booking.status}", 409)
    previous = booking.status
    transition_booking(
        db,
        booking,
        BookingStatus.CANCELLED,
        actor=actor,
        event_type="booking_cancelled",
        message=f"Booking cancelled ({reason or 'no reason given'})",
        payload={"reason": reason, "previous_status": previous},
        emit=emit,
    )
    booking.cancel_reason = reason
    for offer in booking.offers:
        if offer.status == OfferStatus.SENT:
            offer.status = OfferStatus.CANCELLED
            offer.responded_at = utcnow()
            offer.response_note = "booking cancelled"
    request = db.get(ServiceRequest, booking.service_request_id)
    if request is not None and request.status not in (ServiceRequestStatus.BOOKED,):
        request.status = ServiceRequestStatus.CANCELLED
    if sender is not None:
        caller = db.get(CallerModel, booking.caller_id)
        if caller is not None:
            notif.send_notification(
                db,
                sender,
                to=caller.phone,
                body=notif.cancellation_message(reference=booking.reference),
                booking_id=booking.id,
            )
    db.flush()
    return booking


def get_booking(db: Session, booking_id: str) -> Booking:
    return _load_booking(db, booking_id)


def get_booking_by_reference(db: Session, reference: str) -> Booking | None:
    return db.execute(
        select(Booking).where(func.upper(Booking.reference) == reference.upper())
    ).scalar_one_or_none()


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------
def _mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    if len(phone) <= 4:
        return "****"
    return "*" * (len(phone) - 4) + phone[-4:]


def serialize_offer(offer: ProviderOffer) -> dict[str, Any]:
    return {
        "id": offer.id,
        "booking_id": offer.booking_id,
        "provider_id": offer.provider_id,
        "provider_name": offer.provider.business_name if offer.provider else None,
        "sequence": offer.sequence,
        "status": offer.status,
        "amount_minor": offer.amount_minor,
        "amount_display": format_money(offer.amount_minor, offer.currency),
        "currency": offer.currency,
        "eta_minutes": offer.eta_minutes,
        "sent_at": isoformat_utc(offer.sent_at),
        "expires_at": isoformat_utc(offer.expires_at),
        "responded_at": isoformat_utc(offer.responded_at),
        "response_note": offer.response_note,
    }


def serialize_dispatch_event(event: DispatchEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "booking_id": event.booking_id,
        "service_request_id": event.service_request_id,
        "emergency_incident_id": event.emergency_incident_id,
        "call_route_id": event.call_route_id,
        "event_type": event.event_type,
        "actor": event.actor,
        "message": event.message,
        "payload": event.payload or {},
        "created_at": isoformat_utc(event.created_at),
    }


def latest_offer(booking: Booking) -> ProviderOffer | None:
    if not booking.offers:
        return None
    return max(booking.offers, key=lambda o: (o.sequence, o.sent_at))


def serialize_booking(
    db: Session,
    booking: Booking,
    *,
    include_events: bool = False,
    public: bool = False,
) -> dict[str, Any]:
    provider = booking.provider
    caller = db.get(CallerModel, booking.caller_id)
    offer = latest_offer(booking)
    from sqlalchemy import or_

    events = db.execute(
        select(DispatchEvent)
        .where(
            or_(
                DispatchEvent.booking_id == booking.id,
                DispatchEvent.service_request_id == booking.service_request_id,
            )
        )
        .order_by(DispatchEvent.created_at.asc())
    ).scalars().all()
    data: dict[str, Any] = {
        "id": booking.id,
        "reference": booking.reference,
        "status": booking.status,
        "status_label": BOOKING_STATUS_LABELS.get(booking.status, booking.status),
        "is_active": booking.status in ACTIVE_BOOKING_STATUSES,
        "service_type": booking.service_type,
        "service_label": SERVICE_LABELS.get(booking.service_type, booking.service_type),
        "description": booking.description,
        "location_text": booking.location_text,
        "lat": booking.lat,
        "lon": booking.lon,
        "amount_minor": booking.amount_minor,
        "amount_display": format_money(booking.amount_minor, booking.currency),
        "currency": booking.currency,
        "eta_minutes": booking.eta_minutes,
        "provider": (
            {
                "id": provider.id,
                "business_name": provider.business_name,
                "rating": provider.rating,
                "verification_label": provider.verification_label,
                "is_demo": provider.is_demo,
                "contact_phone": None if public else provider.contact_phone,
            }
            if provider is not None
            else None
        ),
        "offer": serialize_offer(offer) if offer else None,
        "offers": [serialize_offer(o) for o in sorted(booking.offers, key=lambda o: o.sequence)],
        "caller": {
            "id": None if public else booking.caller_id,
            "phone_masked": _mask_phone(caller.phone if caller else ""),
        },
        "created_at": isoformat_utc(booking.created_at),
        "updated_at": isoformat_utc(booking.updated_at),
        "approved_at": isoformat_utc(booking.approved_at),
        "accepted_at": isoformat_utc(booking.accepted_at),
        "completed_at": isoformat_utc(booking.completed_at),
        "cancel_reason": booking.cancel_reason,
    }
    if include_events:
        data["events"] = [serialize_dispatch_event(e) for e in events]
    return data
