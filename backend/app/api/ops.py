"""Operations dashboard API (admin / operations roles only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..enums import (
    ACTIVE_BOOKING_STATUSES,
    BookingStatus,
    CallStatus,
    IncidentStatus,
    OfferStatus,
    Role,
    VerificationStatus,
)
from ..models import (
    AuditEvent,
    Booking,
    Call,
    CallRoute,
    Conversation,
    DirectoryContact,
    DispatchEvent,
    EmergencyIncident,
    GovernmentService,
    KnowledgeSource,
    Provider,
    ProviderOffer,
    User,
)
from ..services import call_routing, dispatch, emergency, government, inbound_sms, knowledge
from ..services.audit import record_audit
from ..services.dispatch import DispatchError
from ..services.providers import provider_to_dict
from ..timeutil import isoformat_utc, utcnow
from .deps import get_ctx, get_db, require_roles

router = APIRouter(prefix="/api/ops", tags=["operations"])

_ops = require_roles(Role.ADMIN, Role.OPERATIONS)


class CancelRequest(BaseModel):
    reason: str = Field(default="cancelled by operator", max_length=240)


class CloseIncidentRequest(BaseModel):
    note: str | None = Field(default=None, max_length=240)


class VerificationUpdate(BaseModel):
    status: str


class DirectoryContactUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=180)
    department: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=600)
    phone_numbers: list[str] | None = None
    active: bool | None = None


@router.get("/overview")
def overview(db: Session = Depends(get_db), user: User = Depends(_ops)):
    now = utcnow()

    def count(model, *conditions) -> int:
        stmt = select(func.count()).select_from(model)
        if conditions:
            stmt = stmt.where(*conditions)
        return int(db.execute(stmt).scalar_one())

    return {
        "active_calls": count(Call, Call.status == CallStatus.IN_PROGRESS),
        "total_calls": count(Call),
        "active_bookings": count(Booking, Booking.status.in_(ACTIVE_BOOKING_STATUSES)),
        "pending_offers": count(
            ProviderOffer,
            ProviderOffer.status == OfferStatus.SENT,
            ProviderOffer.expires_at > now,
        ),
        "accepted_requests": count(
            Booking,
            Booking.status.in_(
                (
                    BookingStatus.PROVIDER_ACCEPTED,
                    BookingStatus.PROVIDER_EN_ROUTE,
                    BookingStatus.PROVIDER_ARRIVED,
                    BookingStatus.IN_PROGRESS,
                )
            ),
        ),
        "completed_requests": count(Booking, Booking.status == BookingStatus.COMPLETED),
        "open_incidents": count(
            EmergencyIncident,
            EmergencyIncident.status.in_((IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED)),
        ),
        "providers_online": count(
            Provider,
            Provider.availability.is_(True),
            Provider.verification_status == VerificationStatus.VERIFIED,
        ),
        "providers_total": count(Provider),
        "active_routes": count(
            CallRoute,
            CallRoute.status.in_(("requested", "dialing", "connected")),
        ),
        "generated_at": isoformat_utc(now),
    }


@router.get("/bookings")
def list_bookings(
    active_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    statement = select(Booking).order_by(Booking.created_at.desc()).limit(limit)
    if active_only:
        statement = statement.where(Booking.status.in_(ACTIVE_BOOKING_STATUSES))
    bookings = db.execute(statement).scalars().all()
    return {"bookings": [dispatch.serialize_booking(db, b) for b in bookings]}


@router.get("/bookings/{booking_id}")
def get_booking(booking_id: str, db: Session = Depends(get_db), user: User = Depends(_ops)):
    booking = dispatch.get_booking(db, booking_id)
    return dispatch.serialize_booking(db, booking, include_events=True)


@router.post("/bookings/{booking_id}/cancel")
def cancel_booking(
    booking_id: str,
    payload: CancelRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    ctx = get_ctx(request)
    booking = dispatch.cancel_booking(
        db,
        booking_id,
        actor=f"operator:{user.id}",
        reason=payload.reason,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="booking_cancelled_by_operator",
        resource_type="booking",
        resource_id=booking.id,
        details={"reason": payload.reason},
    )
    db.flush()
    return dispatch.serialize_booking(db, booking)


@router.get("/incidents")
def list_incidents(
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    incidents = emergency.list_incidents(db, status=status, limit=limit)
    return {"incidents": [emergency.serialize_incident(i) for i in incidents]}


@router.post("/incidents/{incident_id}/acknowledge")
def acknowledge_incident(
    incident_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    ctx = get_ctx(request)
    incident = emergency.acknowledge_incident(db, incident_id, actor=user.email, emit=ctx.emit)
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="incident_acknowledged",
        resource_type="emergency_incident",
        resource_id=incident.id,
    )
    db.flush()
    return emergency.serialize_incident(incident)


@router.post("/incidents/{incident_id}/close")
def close_incident(
    incident_id: str,
    payload: CloseIncidentRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    ctx = get_ctx(request)
    incident = emergency.close_incident(db, incident_id, actor=user.email, note=payload.note, emit=ctx.emit)
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="incident_closed",
        resource_type="emergency_incident",
        resource_id=incident.id,
        details={"note": payload.note},
    )
    db.flush()
    return emergency.serialize_incident(incident)


@router.get("/providers")
def list_providers(db: Session = Depends(get_db), user: User = Depends(_ops)):
    providers = db.execute(select(Provider).order_by(Provider.business_name.asc())).scalars().all()
    return {"providers": [provider_to_dict(p) for p in providers]}


@router.post("/providers/{provider_id}/verification")
def update_verification(
    provider_id: str,
    payload: VerificationUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    provider = db.get(Provider, provider_id)
    if provider is None:
        from ..services.dispatch import DispatchError

        raise DispatchError("provider_not_found", "Provider not found", 404)
    try:
        status = VerificationStatus(payload.status)
    except ValueError as exc:
        from ..services.dispatch import DispatchError

        raise DispatchError("invalid_status", "Unknown verification status", 422) from exc
    provider.verification_status = status
    provider.updated_at = utcnow()
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="provider_verification_updated",
        resource_type="provider",
        resource_id=provider.id,
        details={"status": str(status)},
    )
    get_ctx(request).emit({"type": "provider.updated", "provider_id": provider.id})
    db.flush()
    return provider_to_dict(provider)


@router.get("/calls")
def list_calls(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    calls = db.execute(select(Call).order_by(Call.started_at.desc()).limit(limit)).scalars().all()
    result = []
    for call in calls:
        conversation = db.get(Conversation, call.conversation_id) if call.conversation_id else None
        state = (conversation.state if conversation else {}) or {}
        result.append(
            {
                "id": call.id,
                "twilio_call_sid": call.twilio_call_sid,
                "from_masked": _mask(call.from_number),
                "to_masked": _mask(call.to_number),
                "direction": call.direction,
                "status": call.status,
                "started_at": isoformat_utc(call.started_at),
                "ended_at": isoformat_utc(call.ended_at),
                "conversation_id": call.conversation_id,
                "summary": {
                    "flow": state.get("flow"),
                    "stage": state.get("stage"),
                    "service_type": state.get("service_type"),
                    "booking_id": state.get("booking_id"),
                    "emergency_incident_id": state.get("emergency_incident_id"),
                    "demo": bool(state.get("demo_mode")),
                },
            }
        )
    return {"calls": result}


@router.get("/events")
def list_dispatch_events(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    events = db.execute(
        select(DispatchEvent).order_by(DispatchEvent.created_at.desc()).limit(limit)
    ).scalars().all()
    return {"events": [dispatch.serialize_dispatch_event(e) for e in events]}


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    events = db.execute(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)).scalars().all()
    return {
        "events": [
            {
                "id": e.id,
                "actor_type": e.actor_type,
                "actor_id": e.actor_id,
                "action": e.action,
                "resource_type": e.resource_type,
                "resource_id": e.resource_id,
                "details": e.details or {},
                "created_at": isoformat_utc(e.created_at),
            }
            for e in events
        ]
    }


# ---------------------------------------------------------------------------
# Contact directory, call routes and SMS knowledge library
# ---------------------------------------------------------------------------
@router.get("/directory")
def list_directory(db: Session = Depends(get_db), user: User = Depends(_ops)):
    contacts = db.execute(select(DirectoryContact).order_by(DirectoryContact.display_name.asc())).scalars().all()
    return {"contacts": [call_routing.serialize_contact(c) for c in contacts]}


@router.patch("/directory/{contact_id}")
def update_directory_contact(
    contact_id: str,
    payload: DirectoryContactUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    contact = db.get(DirectoryContact, contact_id)
    if contact is None:
        raise DispatchError("contact_not_found", "Directory contact not found", 404)
    if payload.phone_numbers is not None:
        numbers = [n.strip() for n in payload.phone_numbers if n and n.strip()]
        if not numbers or not call_routing.valid_phone_numbers(numbers):
            raise DispatchError(
                "invalid_phone_numbers",
                "phone_numbers must contain E.164 numbers such as +2348012345678",
                422,
            )
        contact.phone_numbers = numbers
    if payload.display_name is not None and payload.display_name.strip():
        contact.display_name = payload.display_name.strip()
    if payload.department is not None:
        contact.department = payload.department.strip()
    if payload.description is not None:
        contact.description = payload.description
    if payload.active is not None:
        contact.active = bool(payload.active)
    contact.updated_at = utcnow()
    record_audit(
        db,
        actor_type=user.role,
        actor_id=user.id,
        action="directory_contact_updated",
        resource_type="directory_contact",
        resource_id=contact.id,
        details={
            "phone_numbers_changed": payload.phone_numbers is not None,
            "active": contact.active,
        },
    )
    get_ctx(request).emit({"type": "directory.updated", "contact_id": contact.id})
    db.flush()
    return call_routing.serialize_contact(contact)


@router.get("/routes")
def list_routes(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    routes = db.execute(
        select(CallRoute).order_by(CallRoute.created_at.desc()).limit(limit)
    ).scalars().all()
    return {"routes": [call_routing.serialize_route(r) for r in routes]}


@router.get("/knowledge")
def list_knowledge(db: Session = Depends(get_db), user: User = Depends(_ops)):
    entries = db.execute(select(KnowledgeSource).order_by(KnowledgeSource.title.asc())).scalars().all()
    return {"entries": [knowledge.serialize_knowledge(e) for e in entries]}


@router.get("/government")
def list_government_guides(db: Session = Depends(get_db), user: User = Depends(_ops)):
    services = government.list_services(db, active_only=False)
    return {
        "services": [government.serialize_service(service) for service in services],
        "disclaimer": government.GOVERNMENT_DISCLAIMER,
    }


@router.get("/sms")
def list_inbound_sms(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(_ops),
):
    return {"messages": inbound_sms.list_recent_sms(db, limit=limit)}


def _mask(phone: str) -> str:
    if not phone:
        return ""
    return "*" * max(0, len(phone) - 4) + phone[-4:]
