"""Backend tools exposed to the ONECALL orchestrator.

Every tool has a typed Pydantic input schema (also used as the OpenAI
function-calling schema), typed output, validation, authorisation checks and
audit/dispatch logging for state-changing actions. The LLM can only *request*
a tool; the implementations here enforce approval, eligibility and state
transitions.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..enums import SERVICE_CATEGORY_MAP
from ..models import (
    Call,
    Caller,
    Conversation,
    DirectoryContact,
    Provider,
    ServiceRequest,
    SmsMessage,
)
from ..services import (
    call_routing,
    dispatch,
    emergency,
    emergency_connect,
    government,
    knowledge,
    notifications,
    providers,
)
from ..services.audit import record_audit
from ..services.location import geocode_text
from ..services.notifications import NotificationSender, format_money
from ..services.providers import ProviderMatch, get_provider_service, haversine_km
from ..timeutil import isoformat_utc, utcnow
from . import rules


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ToolContext:
    db: Session
    settings: Settings
    conversation: Conversation
    call: Call
    caller: Caller
    sender: NotificationSender
    emit: Callable[[dict[str, Any]], None] | None = None
    acting_provider_id: str | None = None
    acting_actor: str = "caller"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def state(self) -> dict[str, Any]:
        # Return a copy: mutating the stored dict in place would defeat
        # SQLAlchemy's change tracking on the JSON column.
        return copy.deepcopy(self.conversation.state or {})

    def save_state(self, state: dict[str, Any]) -> None:
        # Assign a fresh dict so SQLAlchemy detects the JSON column change.
        self.conversation.state = copy.deepcopy(dict(state))
        self.conversation.updated_at = utcnow()


# ---------------------------------------------------------------------------
# Input models (also the function-calling schemas)
# ---------------------------------------------------------------------------
class ClassifyRequestInput(BaseModel):
    text: str = Field(description="The caller's latest utterance.")


class DetectEmergencyInput(BaseModel):
    text: str = Field(description="The caller's latest utterance.")


class CaptureLocationInput(BaseModel):
    raw_text: str = Field(description="Location words spoken by the caller, e.g. 'Lekki-Epe Expressway'.")


class ConfirmLocationInput(BaseModel):
    confirmed: bool = Field(description="True if the caller confirmed the location.")


class SearchProvidersInput(BaseModel):
    service_type: str = Field(description="One of: mechanic, towing, electrician, plumber, technician.")
    lat: float | None = Field(default=None, description="Latitude; defaults to the captured location.")
    lon: float | None = Field(default=None, description="Longitude; defaults to the captured location.")
    limit: int = Field(default=3, ge=1, le=5)


class ProviderIdInput(BaseModel):
    provider_id: str


class GetQuoteInput(BaseModel):
    provider_id: str
    service_type: str


class CreateServiceRequestInput(BaseModel):
    service_type: str = Field(description="One of: mechanic, towing, electrician, plumber, technician.")
    description: str = Field(default="", description="Short summary of what the caller needs.")
    location_text: str | None = Field(default=None, description="Caller location; defaults to captured location.")


class RecordApprovalInput(BaseModel):
    service_request_id: str
    approved: bool
    provider_id: str | None = None
    amount_minor: int | None = Field(default=None, description="Quoted amount in minor units (kobo).")
    currency: str | None = None
    eta_minutes: int | None = None


class SendOfferInput(BaseModel):
    service_request_id: str
    provider_id: str


class AcceptRequestInput(BaseModel):
    offer_id: str
    eta_minutes: int | None = None
    note: str | None = None


class DeclineRequestInput(BaseModel):
    offer_id: str
    reason: str | None = None


class TrackRequestInput(BaseModel):
    booking_id: str | None = None
    reference: str | None = None


class CancelRequestInput(BaseModel):
    booking_id: str | None = None
    reason: str | None = None


class NotifyCallerInput(BaseModel):
    message: str = Field(description="Short SMS text for the caller.")
    booking_id: str | None = None


class EmergencyIncidentInput(BaseModel):
    kind: str = Field(default="general", description="medical, fire, accident, safety, rescue or general.")
    description: str = Field(description="What the caller reported.")
    location_text: str | None = None
    lat: float | None = None
    lon: float | None = None


class UpdateEmergencyLocationInput(BaseModel):
    location_text: str
    lat: float | None = None
    lon: float | None = None
    incident_id: str | None = None


class ConnectEmergencyServicesInput(BaseModel):
    incident_id: str | None = Field(
        default=None,
        description="Emergency incident id; defaults to the active emergency incident on this call.",
    )


class SearchDirectoryInput(BaseModel):
    query: str = Field(
        description="The caller's words describing who they want to reach, e.g. 'GTBank customer support'."
    )


class RouteCallToContactInput(BaseModel):
    contact_id: str = Field(description="Directory contact id returned by search_directory.")


class SearchGovernmentServicesInput(BaseModel):
    query: str = Field(
        description="The caller's words for the government service, e.g. 'I need a drivers license' or 'renew my passport'."
    )


class GetGovernmentServiceInput(BaseModel):
    service_id: str = Field(description="Government guide id or slug returned by search_government_services.")


class SendGovernmentChecklistSmsInput(BaseModel):
    service_id: str | None = Field(
        default=None,
        description="Government service id; defaults to the guide currently in context on this call.",
    )


class BookingRefInput(BaseModel):
    booking_id: str | None = Field(
        default=None,
        description="Booking id; defaults to the booking on this call or the caller's most recent booking.",
    )


class CallerMessagesInput(BaseModel):
    limit: int = Field(default=5, ge=1, le=20, description="How many recent inbound SMS to return.")


class SendInformationSmsInput(BaseModel):
    query: str = Field(
        description="The caller's words for what they want information about, e.g. 'jollof rice' or 'I want to cook a meal'."
    )
    title: str | None = Field(
        default=None,
        description="Short title for LLM-generated information, e.g. 'Creamy Tomato Pasta'. Only needed when no stored entry matched.",
    )
    sms_body: str | None = Field(
        default=None,
        description=(
            "LLM-generated SMS text for a request that is not in the library yet: concise plain text with the "
            "ingredients and short steps (or key points), at most about 500 characters, no emoji or markdown. "
            "The backend validates it, stores it in the SMS information library (source='llm_agent') and sends it."
        ),
    )
    summary: str | None = Field(
        default=None,
        description="One short spoken sentence summarising the generated content (e.g. the ingredients) for the voice reply.",
    )


class EscalateToHumanInput(BaseModel):
    reason: str
    incident_id: str | None = None
    booking_id: str | None = None


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
def _require_category(service_type: str) -> None:
    if service_type not in SERVICE_CATEGORY_MAP:
        raise ToolError("unknown_service_type", f"Unsupported service type: {service_type}")


def _get_request(ctx: ToolContext, service_request_id: str) -> ServiceRequest:
    request = ctx.db.get(ServiceRequest, service_request_id)
    if request is None:
        raise ToolError("service_request_not_found", "Service request not found")
    if request.caller_id != ctx.caller.id and ctx.acting_actor not in ("ops", "admin", "system"):
        raise ToolError("forbidden", "This service request belongs to another caller")
    return request


def _resolve_candidate(ctx: ToolContext, service_request: ServiceRequest, provider_id: str) -> ProviderMatch:
    provider = ctx.db.get(Provider, provider_id)
    if provider is None:
        raise ToolError("provider_not_found", "Provider not found")
    service = get_provider_service(ctx.db, provider_id, service_request.service_type)
    if service is None:
        raise ToolError("provider_not_eligible", "Provider does not offer this service")
    if provider.lat is None or provider.lon is None:  # pragma: no cover
        raise ToolError("provider_not_eligible", "Provider has no service location")
    distance_km = 0.0
    if service_request.lat is not None and service_request.lon is not None:
        distance_km = haversine_km(service_request.lat, service_request.lon, provider.lat, provider.lon)
    from ..enums import AccountStatus, VerificationStatus

    if provider.verification_status != VerificationStatus.VERIFIED:
        raise ToolError("provider_not_eligible", "Provider is not verified")
    if provider.account_status != AccountStatus.ACTIVE:
        raise ToolError("provider_not_eligible", "Provider account is not active")
    if not provider.availability:
        raise ToolError("provider_not_eligible", "Provider is not currently available")
    if distance_km > provider.service_radius_km:
        raise ToolError("provider_not_eligible", "Provider does not serve this location")
    return ProviderMatch(
        provider_id=provider.id,
        business_name=provider.business_name,
        service_type=service.service_type,
        distance_km=distance_km,
        rating=provider.rating,
        completed_jobs=provider.completed_jobs,
        amount_minor=service.base_price_minor,
        currency=service.currency,
        eta_minutes=service.default_eta_minutes,
        quote_method=service.quote_method,
        description=service.description or provider.description,
        score=providers.rank_score(distance_km, provider.rating, provider.completed_jobs),
        verification_label=provider.verification_label,
        is_demo=provider.is_demo,
        lat=provider.lat,
        lon=provider.lon,
        service_radius_km=provider.service_radius_km,
        contact_phone=provider.contact_phone,
    )


def tool_classify_request(ctx: ToolContext, payload: ClassifyRequestInput) -> dict:
    return rules.classify_request(payload.text).to_dict()


def tool_detect_emergency(ctx: ToolContext, payload: DetectEmergencyInput) -> dict:
    signal = rules.detect_emergency(payload.text)
    return {
        "emergency": signal.emergency,
        "kind": signal.kind,
        "matched": list(signal.matched),
        "guidance": rules.emergency_guidance(signal.kind) if signal.emergency else [],
    }


def tool_capture_location(ctx: ToolContext, payload: CaptureLocationInput) -> dict:
    result = geocode_text(payload.raw_text)
    if result is None:
        return {"resolved": False, "raw_text": payload.raw_text}
    state = ctx.state
    state["location"] = {
        "raw_text": payload.raw_text,
        "location_text": result.location_text,
        "lat": result.lat,
        "lon": result.lon,
        "confirmed": False,
    }
    ctx.save_state(state)
    return {
        "resolved": True,
        "location_text": result.location_text,
        "lat": result.lat,
        "lon": result.lon,
        "confirmed": False,
    }


def tool_confirm_location(ctx: ToolContext, payload: ConfirmLocationInput) -> dict:
    state = ctx.state
    location = state.get("location")
    if not location:
        raise ToolError("location_missing", "No captured location to confirm")
    location["confirmed"] = bool(payload.confirmed)
    state["location"] = location
    ctx.save_state(state)
    return dict(location, confirmed=bool(payload.confirmed))


def tool_search_providers(ctx: ToolContext, payload: SearchProvidersInput) -> dict:
    _require_category(payload.service_type)
    state = ctx.state
    location = state.get("location") or {}
    lat = payload.lat if payload.lat is not None else location.get("lat")
    lon = payload.lon if payload.lon is not None else location.get("lon")
    if lat is None or lon is None:
        raise ToolError("location_missing", "Capture and confirm the caller's location first")
    # Personal-assistant memory: remember where the caller needed service so a
    # later call can offer "Should I use your last location, …?".
    if location.get("location_text"):
        ctx.caller.saved_location_text = location["location_text"]
        ctx.caller.saved_lat = float(lat)
        ctx.caller.saved_lon = float(lon)
        ctx.caller.saved_location_updated_at = utcnow()
        ctx.db.flush()

    matches = providers.search_providers(
        ctx.db, payload.service_type, lat, lon, limit=payload.limit
    )
    candidates = [m.public_dict() for m in matches]
    state["candidates"] = candidates
    state["candidates_service_type"] = payload.service_type
    ctx.save_state(state)
    return {
        "service_type": payload.service_type,
        "location_text": location.get("location_text", ""),
        "count": len(candidates),
        "candidates": candidates,
        "data_note": "Demo providers. Availability and prices are demonstration data.",
    }


def tool_check_provider_availability(ctx: ToolContext, payload: ProviderIdInput) -> dict:
    provider = ctx.db.get(Provider, payload.provider_id)
    if provider is None:
        raise ToolError("provider_not_found", "Provider not found")
    from ..enums import AccountStatus, VerificationStatus

    return {
        "provider_id": provider.id,
        "available": bool(
            provider.availability
            and provider.verification_status == VerificationStatus.VERIFIED
            and provider.account_status == AccountStatus.ACTIVE
        ),
        "verification_status": provider.verification_status,
        "account_status": provider.account_status,
        "availability": provider.availability,
    }


def tool_retrieve_provider_details(ctx: ToolContext, payload: ProviderIdInput) -> dict:
    provider = ctx.db.get(Provider, payload.provider_id)
    if provider is None:
        raise ToolError("provider_not_found", "Provider not found")
    data = providers.provider_public_dict(provider)
    state = ctx.state
    location = state.get("location") or {}
    if location.get("lat") is not None:
        data["distance_km"] = round(
            haversine_km(location["lat"], location["lon"], provider.lat, provider.lon), 2
        )
    return data


def tool_get_service_quote(ctx: ToolContext, payload: GetQuoteInput) -> dict:
    _require_category(payload.service_type)
    state = ctx.state
    location = state.get("location") or {}
    quote = providers.quote_for_provider(
        ctx.db,
        payload.provider_id,
        payload.service_type,
        location.get("lat"),
        location.get("lon"),
    )
    if quote is None:
        raise ToolError("quote_unavailable", "No stored pricing for that provider and service")
    return quote


def tool_create_service_request(ctx: ToolContext, payload: CreateServiceRequestInput) -> dict:
    _require_category(payload.service_type)
    state = ctx.state
    location = state.get("location") or {}
    location_text = payload.location_text or location.get("location_text") or ""
    existing = None
    if state.get("service_request_id"):
        existing = ctx.db.get(ServiceRequest, state["service_request_id"])
    if existing is not None and existing.status in ("open", "matched"):
        existing.service_type = payload.service_type
        existing.description = payload.description or existing.description
        existing.location_text = location_text
        if location.get("lat") is not None:
            existing.lat = location["lat"]
            existing.lon = location["lon"]
        existing.updated_at = utcnow()
        ctx.db.flush()
        request = existing
    else:
        counter = int(state.get("request_counter", 0)) + 1
        state["request_counter"] = counter
        request = dispatch.create_service_request(
            ctx.db,
            caller_id=ctx.caller.id,
            call_id=ctx.call.id,
            service_type=payload.service_type,
            description=payload.description,
            location_text=location_text,
            lat=location.get("lat"),
            lon=location.get("lon"),
            idempotency_key=f"conv:{ctx.conversation.id}:{payload.service_type}:{counter}",
        )
    state["service_request_id"] = request.id
    state["service_type"] = payload.service_type
    state["category"] = request.category
    state["description"] = request.description
    ctx.save_state(state)
    return {
        "service_request_id": request.id,
        "status": request.status,
        "service_type": request.service_type,
        "category": request.category,
        "location_text": request.location_text,
        "approval_status": request.approval_status,
    }


def tool_record_caller_approval(ctx: ToolContext, payload: RecordApprovalInput) -> dict:
    request = _get_request(ctx, payload.service_request_id)
    amount_minor = payload.amount_minor
    currency = payload.currency
    eta_minutes = payload.eta_minutes
    if payload.approved and payload.provider_id and amount_minor is None:
        quote = providers.quote_for_provider(ctx.db, payload.provider_id, request.service_type)
        if quote is None:
            raise ToolError("quote_unavailable", "No stored quote for that provider")
        amount_minor = quote["amount_minor"]
        currency = currency or quote["currency"]
        eta_minutes = eta_minutes if eta_minutes is not None else quote["eta_minutes"]
    request = dispatch.record_caller_approval(
        ctx.db,
        request,
        approved=payload.approved,
        provider_id=payload.provider_id,
        amount_minor=amount_minor,
        currency=currency,
        eta_minutes=eta_minutes,
        actor=ctx.acting_actor,
        emit=ctx.emit,
    )
    state = ctx.state
    state["approval"] = {
        "service_request_id": request.id,
        "approved": bool(payload.approved),
        "provider_id": payload.provider_id,
        "amount_minor": amount_minor,
        "eta_minutes": eta_minutes,
    }
    ctx.save_state(state)
    return {
        "service_request_id": request.id,
        "approval_status": request.approval_status,
        "approved_provider_id": request.approved_provider_id,
        "approved_amount_minor": request.approved_amount_minor,
        "approved_eta_minutes": request.approved_eta_minutes,
    }


def tool_send_provider_offer(ctx: ToolContext, payload: SendOfferInput) -> dict:
    request = _get_request(ctx, payload.service_request_id)
    candidate = _resolve_candidate(ctx, request, payload.provider_id)
    booking, offer = dispatch.send_provider_offer(
        ctx.db,
        service_request=request,
        candidate=candidate,
        actor=ctx.acting_actor,
        timeout_seconds=ctx.settings.offer_timeout_seconds,
        emit=ctx.emit,
    )
    state = ctx.state
    state["booking_id"] = booking.id
    state["booking_reference"] = booking.reference
    state["selected_provider_id"] = payload.provider_id
    state["selected_provider_name"] = candidate.business_name
    state["offer_id"] = offer.id if offer else None
    state["stage"] = "awaiting_provider"
    ctx.save_state(state)
    return {
        "booking_id": booking.id,
        "reference": booking.reference,
        "status": booking.status,
        "status_label": dispatch.BOOKING_STATUS_LABELS.get(booking.status, booking.status),
        "offer_id": offer.id if offer else None,
        "offer_status": offer.status if offer else None,
        "offer_expires_at": isoformat_utc(offer.expires_at) if offer else None,
        "provider_name": candidate.business_name,
        "amount_minor": candidate.amount_minor,
        "amount_display": format_money(candidate.amount_minor, candidate.currency),
        "eta_minutes": candidate.eta_minutes,
        "accepted": False,
        "note": "Offer sent. The provider has NOT accepted yet; wait for confirmation.",
    }


def tool_accept_service_request(ctx: ToolContext, payload: AcceptRequestInput) -> dict:
    if not ctx.acting_provider_id:
        raise ToolError("forbidden", "Only the authenticated provider can accept an offer")
    booking = dispatch.accept_offer(
        ctx.db,
        payload.offer_id,
        provider_id=ctx.acting_provider_id,
        actor_user_id=ctx.acting_actor,
        eta_minutes=payload.eta_minutes,
        note=payload.note,
        timeout_seconds=ctx.settings.offer_timeout_seconds,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    return {
        "booking_id": booking.id,
        "reference": booking.reference,
        "status": booking.status,
        "accepted": True,
        "eta_minutes": booking.eta_minutes,
    }


def tool_decline_service_request(ctx: ToolContext, payload: DeclineRequestInput) -> dict:
    if not ctx.acting_provider_id:
        raise ToolError("forbidden", "Only the authenticated provider can decline an offer")
    result = dispatch.decline_offer(
        ctx.db,
        payload.offer_id,
        provider_id=ctx.acting_provider_id,
        reason=payload.reason,
        actor_user_id=ctx.acting_actor,
        timeout_seconds=ctx.settings.offer_timeout_seconds,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    return {
        "booking_id": result["booking"].id,
        "booking_status": result["booking"].status,
        "next_offer_id": result["next_offer"].id if result["next_offer"] else None,
        "next_provider_id": result["next_offer"].provider_id if result["next_offer"] else None,
    }


def tool_get_caller_messages(ctx: ToolContext, payload: CallerMessagesInput) -> dict:
    """Recent inbound SMS the caller sent to ONECALL (e.g. a long address mid-call)."""
    rows = ctx.db.execute(
        select(SmsMessage)
        .where(SmsMessage.from_number == ctx.caller.phone)
        .order_by(SmsMessage.created_at.desc())
        .limit(payload.limit)
    ).scalars().all()
    return {
        "count": len(rows),
        "messages": [
            {
                "id": row.id,
                "body": row.body,
                "received_at": isoformat_utc(row.created_at),
                "linked_to_this_call": row.conversation_id == ctx.conversation.id,
                "media_count": row.media_count,
            }
            for row in rows
        ],
    }


# ---------------------------------------------------------------------------
# Government service guides
# ---------------------------------------------------------------------------
def tool_search_government_services(ctx: ToolContext, payload: SearchGovernmentServicesInput) -> dict:
    matches = government.find_services(ctx.db, payload.query)
    return {
        "query": payload.query,
        "count": len(matches),
        "matches": matches,
        "disclaimer": government.GOVERNMENT_DISCLAIMER,
        "note": (
            "Curated public-service guides, not an official government feed. Call get_government_service "
            "with a matching id for the full documents, steps and official portal. Never invent fees, "
            "documents or processing times."
        ),
    }


def tool_get_government_service(ctx: ToolContext, payload: GetGovernmentServiceInput) -> dict:
    service = government.get_service(ctx.db, payload.service_id or "")
    if service is None:
        raise ToolError("service_not_found", "Government service guide not found")
    state = ctx.state
    state["gov_service_id"] = service.id
    ctx.save_state(state)
    return government.serialize_service(service)


def tool_send_government_checklist_sms(
    ctx: ToolContext, payload: SendGovernmentChecklistSmsInput
) -> dict:
    service_id = payload.service_id or ctx.state.get("gov_service_id")
    if not service_id:
        raise ToolError("service_missing", "No government service is selected on this call")
    service = government.get_service(ctx.db, service_id)
    if service is None:
        raise ToolError("service_not_found", "Government service guide not found")
    record = government.send_checklist_sms(ctx.db, ctx.sender, caller=ctx.caller, service=service)
    ctx.db.flush()
    state = ctx.state
    state["gov_service_id"] = service.id
    ctx.save_state(state)
    return {
        "notification_id": record.id,
        "delivery": record.status,
        "service": service.name,
        "agency": service.agency,
        "official_url": service.official_url,
        "documents": list(service.documents or []),
        "steps": list(service.steps or []),
        "sms_preview": government.build_checklist_sms(service)[:200],
        "note": (
            "delivery='sent' means the SMS was handed to Twilio; 'simulated' means SMS is not connected "
            "(demo or Demo Mode) and nothing reached the caller's phone; 'failed' means the send failed. "
            "Tell the caller the official URL and first step when it was not sent."
        ),
    }


def tool_send_official_link_sms(ctx: ToolContext, payload: SendGovernmentChecklistSmsInput) -> dict:
    service_id = payload.service_id or ctx.state.get("gov_service_id")
    if not service_id:
        raise ToolError("service_missing", "No government service is selected on this call")
    service = government.get_service(ctx.db, service_id)
    if service is None:
        raise ToolError("service_not_found", "Government service guide not found")
    body = (
        f"[ONECALL official link] {service.name} ({service.agency}) — {service.official_url}. "
        "Curated guide only; confirm details on the official portal."
    )[:600]
    record = notifications.send_notification(
        ctx.db, ctx.sender, to=ctx.caller.phone, body=body[:600], channel="sms"
    )
    ctx.db.flush()
    return {
        "notification_id": record.id,
        "delivery": record.status,
        "service": service.name,
        "official_url": service.official_url,
    }


# ---------------------------------------------------------------------------
# Directions, tracking links and other SMS links
# ---------------------------------------------------------------------------
_DIRECTIONS_READY_STATUSES = {
    "PROVIDER_ACCEPTED",
    "PROVIDER_EN_ROUTE",
    "PROVIDER_ARRIVED",
    "IN_PROGRESS",
    "COMPLETED",
}


def tool_send_directions_sms(ctx: ToolContext, payload: BookingRefInput) -> dict:
    booking = _resolve_booking(ctx, payload.booking_id, None)
    provider = None
    if booking.provider_id:
        provider = ctx.db.get(Provider, booking.provider_id)
    if provider is None or booking.status not in _DIRECTIONS_READY_STATUSES:
        raise ToolError(
            "no_provider_assigned",
            "No provider is assigned to this booking yet, so there are no directions to send.",
        )
    origin_lat, origin_lon = booking.lat, booking.lon
    if origin_lat is None or origin_lon is None:
        origin_lat, origin_lon = ctx.caller.saved_lat, ctx.caller.saved_lon
    pin_url = (
        f"https://www.google.com/maps/search/?api=1&query={provider.lat:.6f},{provider.lon:.6f}"
    )
    has_origin = origin_lat is not None and origin_lon is not None
    if has_origin:
        directions_url = (
            "https://www.google.com/maps/dir/?api=1"
            f"&origin={float(origin_lat):.6f},{float(origin_lon):.6f}"
            f"&destination={provider.lat:.6f},{provider.lon:.6f}"
        )
        distance_km = round(haversine_km(float(origin_lat), float(origin_lon), provider.lat, provider.lon), 1)
    else:
        directions_url = pin_url
        distance_km = None
    prefix = f"ONECALL directions to {provider.business_name}: "
    address = provider.address or "see map pin"
    tail = f" Open in Maps (directions): {directions_url} . Map pin: {pin_url}"
    budget = max(0, 600 - len(prefix) - len(tail) - 1)
    if len(address) > budget:
        address = (address[: max(0, budget - 1)].rstrip() + "…") if budget > 0 else ""
    body = (prefix + address + tail)[:600]
    record = notifications.send_notification(
        ctx.db, ctx.sender, to=ctx.caller.phone, body=body, booking_id=booking.id, channel="sms"
    )
    ctx.db.flush()
    return {
        "notification_id": record.id,
        "delivery": record.status,
        "provider_name": provider.business_name,
        "provider_address": provider.address,
        "provider_lat": provider.lat,
        "provider_lon": provider.lon,
        "origin_text": booking.location_text or ctx.caller.saved_location_text or "",
        "origin_lat": origin_lat,
        "origin_lon": origin_lon,
        "directions_url": directions_url,
        "map_url": pin_url,
        "distance_km": distance_km,
        "note": (
            "Links open in Google Maps. distance_km is a straight-line estimate, not road distance; "
            "follow the map for roads. delivery is the truthful SMS status."
        ),
    }


def tool_send_tracking_link_sms(ctx: ToolContext, payload: BookingRefInput) -> dict:
    booking = _resolve_booking(ctx, payload.booking_id, None)
    url = notifications.tracking_url(ctx.settings.web_base_url, booking.id)
    body = f"ONECALL: Track booking {booking.reference} here: {url}"
    record = notifications.send_notification(
        ctx.db, ctx.sender, to=ctx.caller.phone, body=body, booking_id=booking.id, channel="sms"
    )
    ctx.db.flush()
    return {
        "notification_id": record.id,
        "delivery": record.status,
        "reference": booking.reference,
        "tracking_url": url,
    }


def _resolve_booking(ctx: ToolContext, booking_id: str | None, reference: str | None):
    state = ctx.state
    booking_id = booking_id or state.get("booking_id")
    booking = None
    if booking_id:
        booking = ctx.db.get(dispatch.Booking, booking_id)
    if booking is None and reference:
        booking = dispatch.get_booking_by_reference(ctx.db, reference)
    if booking is None:
        # Personal-assistant memory: fall back to the caller's most recent
        # booking from any call so "any update on my booking?" works later.
        booking = ctx.db.execute(
            select(dispatch.Booking)
            .where(dispatch.Booking.caller_id == ctx.caller.id)
            .order_by(dispatch.Booking.created_at.desc())
        ).scalars().first()
    if booking is None:
        raise ToolError("booking_not_found", "No booking found for this call")
    if booking.caller_id != ctx.caller.id and ctx.acting_actor not in ("ops", "admin", "system"):
        raise ToolError("forbidden", "This booking belongs to another caller")
    return booking


def tool_track_service_request(ctx: ToolContext, payload: TrackRequestInput) -> dict:
    booking = _resolve_booking(ctx, payload.booking_id, payload.reference)
    data = dispatch.serialize_booking(ctx.db, booking, include_events=False, public=True)
    offer = data.get("offer")
    return {
        "booking_id": data["id"],
        "reference": data["reference"],
        "status": data["status"],
        "status_label": data["status_label"],
        "accepted": booking.status
        not in ("DRAFT", "PENDING_CALLER_APPROVAL", "APPROVED", "OFFERED_TO_PROVIDER"),
        "provider_name": data["provider"]["business_name"] if data["provider"] else None,
        "eta_minutes": data["eta_minutes"],
        "amount_display": data["amount_display"],
        "offer_status": offer["status"] if offer else None,
        "offer_sequence": offer["sequence"] if offer else None,
        "offer_expires_at": offer["expires_at"] if offer else None,
        "offers_sent": len(data["offers"]),
    }


def tool_cancel_service_request(ctx: ToolContext, payload: CancelRequestInput) -> dict:
    booking = _resolve_booking(ctx, payload.booking_id, None)
    booking = dispatch.cancel_booking(
        ctx.db,
        booking.id,
        actor=ctx.acting_actor,
        reason=payload.reason,
        emit=ctx.emit,
        sender=ctx.sender,
        public_base_url=ctx.settings.public_origin,
    )
    state = ctx.state
    state["stage"] = "cancelled"
    ctx.save_state(state)
    return {"booking_id": booking.id, "reference": booking.reference, "status": booking.status}


def tool_notify_caller(ctx: ToolContext, payload: NotifyCallerInput) -> dict:
    record = notifications.send_notification(
        ctx.db,
        ctx.sender,
        to=ctx.caller.phone,
        body=payload.message[:600],
        booking_id=payload.booking_id,
    )
    ctx.db.flush()
    return {
        "notification_id": record.id,
        "status": record.status,
        "channel": record.channel,
    }


def tool_create_emergency_incident(ctx: ToolContext, payload: EmergencyIncidentInput) -> dict:
    location = ctx.state.get("location") or {}
    location_text = payload.location_text or location.get("location_text") or ""
    lat = payload.lat if payload.lat is not None else location.get("lat")
    lon = payload.lon if payload.lon is not None else location.get("lon")
    guidance = rules.emergency_guidance(payload.kind)
    connect_mode = ctx.settings.resolved_emergency_connect_mode
    incident = emergency.create_emergency_incident(
        ctx.db,
        kind=payload.kind,
        description=payload.description,
        caller_phone=ctx.caller.phone,
        call_id=ctx.call.id,
        conversation_id=ctx.conversation.id,
        caller_id=ctx.caller.id,
        location_text=location_text,
        lat=lat,
        lon=lon,
        guidance=guidance,
        simulated=(connect_mode == "simulated"),
        connect_mode=connect_mode,
        emit=ctx.emit,
    )
    state = ctx.state
    state["emergency_incident_id"] = incident.id
    state["emergency_connect_mode"] = connect_mode
    state["emergency_connect_requested"] = False
    ctx.save_state(state)
    return emergency.serialize_incident(incident)


def tool_connect_emergency_services(
    ctx: ToolContext, payload: ConnectEmergencyServicesInput
) -> dict:
    """Request a live transfer / outbound bridge to the configured emergency destination."""
    state = ctx.state
    incident_id = payload.incident_id or state.get("emergency_incident_id")
    if not incident_id:
        raise ToolError("incident_missing", "No emergency incident on this call")
    incident = ctx.db.get(emergency.EmergencyIncident, incident_id)
    if incident is None:
        raise ToolError("incident_not_found", "Emergency incident not found")
    if incident.status == "closed":
        raise ToolError("incident_closed", "Emergency incident is closed")
    result = emergency_connect.request_connect(
        ctx.db,
        incident,
        settings=ctx.settings,
        actor=ctx.acting_actor,
        emit=ctx.emit,
    )
    state = ctx.state
    state["emergency_connect_requested"] = bool(result.get("requested"))
    state["emergency_connect_mode"] = result.get("mode", "simulated")
    if result.get("requested"):
        # The relay WebSocket reads this after sending the reply and ends the
        # Conversation Relay session with a handoff so Twilio can dial out.
        state["pending_handoff"] = {
            "kind": "emergency",
            "incident_id": incident.id,
            "mode": result["mode"],
        }
    ctx.save_state(state)
    return result


def tool_search_directory(ctx: ToolContext, payload: SearchDirectoryInput) -> dict:
    matches = call_routing.find_contacts(ctx.db, payload.query)
    return {
        "query": payload.query,
        "count": len(matches),
        "matches": matches,
        "note": (
            "Demo directory entries use fictional placeholder numbers."
            if any(m.get("is_demo") for m in matches)
            else ""
        ),
    }


def tool_route_call_to_contact(ctx: ToolContext, payload: RouteCallToContactInput) -> dict:
    contact = ctx.db.get(DirectoryContact, payload.contact_id)
    if contact is None:
        raise ToolError("contact_not_found", "Directory contact not found")
    if not contact.active:
        raise ToolError("contact_inactive", "This directory contact is not active")
    result = call_routing.request_route(
        ctx.db,
        contact=contact,
        call=ctx.call,
        conversation=ctx.conversation,
        caller=ctx.caller,
        settings=ctx.settings,
        actor=ctx.acting_actor,
        emit=ctx.emit,
    )
    state = ctx.state
    state["routing_mode"] = result.get("mode")
    if result.get("requested"):
        state["pending_handoff"] = {
            "kind": "route",
            "route_id": result["route_id"],
            "mode": result["mode"],
        }
    ctx.save_state(state)
    return result


def tool_send_information_sms(ctx: ToolContext, payload: SendInformationSmsInput) -> dict:
    lookup = knowledge.lookup_knowledge(ctx.db, payload.query)
    matched = lookup["matched"]
    generated = False

    # The LLM agent may generate content on demand for requests that are not in
    # the library yet. Stored entries always take priority when they match.
    if matched is None and payload.sms_body and payload.sms_body.strip():
        try:
            matched = knowledge.store_generated_entry(
                ctx.db,
                title=payload.title or payload.query,
                sms_body=payload.sms_body,
                summary=payload.summary,
                query=payload.query,
            )
        except ValueError as exc:
            raise ToolError("invalid_sms_content", str(exc)) from exc
        generated = True

    if matched is None:
        return {
            "found": False,
            "title": None,
            "delivery": None,
            "candidates": [entry.title for entry in lookup["candidates"]],
            "summary": "",
            "sms_preview": "",
            "is_demo": True,
            "source": None,
            "generated": False,
            "candidate_hint": (
                "No stored entry matched. If the caller asked for something safe and practical you can help with "
                "(e.g. a dish or simple how-to), call send_information_sms again with the caller's query plus "
                "title, sms_body and summary to generate and store it. Otherwise offer the candidate titles."
            ),
        }

    record = knowledge.send_knowledge_sms(ctx.db, ctx.sender, caller=ctx.caller, entry=matched)
    ctx.db.flush()
    state = ctx.state
    state["last_info_slug"] = matched.slug
    ctx.save_state(state)
    return {
        "found": True,
        "slug": matched.slug,
        "title": matched.title,
        "delivery": record.status,
        "notification_id": record.id,
        "summary": matched.summary,
        "sms_preview": knowledge.build_sms_body(matched)[:200],
        "is_demo": matched.is_demo,
        "source": matched.source,
        "generated": generated,
        "candidates": [],
        "note": (
            "source='seed' is a stored demo entry; source='llm_agent' is text you generated and saved to the SMS "
            "information library. delivery='sent' means the SMS was handed to Twilio; 'simulated' means SMS is "
            "not connected (normal demo or Demo Mode) and nothing reached the caller's phone; 'failed' means the "
            "send failed."
        ),
    }


def tool_update_emergency_location(ctx: ToolContext, payload: UpdateEmergencyLocationInput) -> dict:
    incident_id = payload.incident_id or ctx.state.get("emergency_incident_id")
    if not incident_id:
        raise ToolError("incident_missing", "No emergency incident on this call")
    incident = ctx.db.get(emergency.EmergencyIncident, incident_id)
    if incident is None:
        raise ToolError("incident_not_found", "Incident not found")
    resolved = geocode_text(payload.location_text)
    lat = payload.lat if payload.lat is not None else (resolved.lat if resolved else incident.lat)
    lon = payload.lon if payload.lon is not None else (resolved.lon if resolved else incident.lon)
    text = resolved.location_text if resolved else payload.location_text
    emergency.update_incident_location(ctx.db, incident, location_text=text, lat=lat, lon=lon, emit=ctx.emit)
    return emergency.serialize_incident(incident)


def tool_escalate_to_human(ctx: ToolContext, payload: EscalateToHumanInput) -> dict:
    event = dispatch.record_dispatch_event(
        ctx.db,
        event_type="escalated_to_human",
        booking_id=payload.booking_id,
        emergency_incident_id=payload.incident_id,
        actor=ctx.acting_actor,
        message=f"Human escalation requested: {payload.reason}",
        payload={"reason": payload.reason, "status": "queued_for_operator"},
        emit=ctx.emit,
    )
    record_audit(
        ctx.db,
        actor_type=ctx.acting_actor,
        actor_id=ctx.caller.id,
        action="escalated_to_human",
        resource_type="booking" if payload.booking_id else "emergency_incident",
        resource_id=payload.booking_id or payload.incident_id,
        details={"reason": payload.reason},
    )
    ctx.db.flush()
    return {
        "escalation_id": event.id,
        "status": "queued_for_operator",
        "message": "An ONECALL operator has been alerted in the operations dashboard.",
    }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], dict]

    def openai_schema(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        "classify_request",
        "Identify the service the caller is asking for (mechanic, towing, electrician, plumber, technician) and any information requests.",
        ClassifyRequestInput,
        tool_classify_request,
    ),
    ToolSpec(
        "detect_emergency",
        "Check an utterance for life-threatening emergency signals. Returns the emergency kind and approved safety guidance.",
        DetectEmergencyInput,
        tool_detect_emergency,
    ),
    ToolSpec(
        "capture_location",
        "Resolve the caller's location from their words against the Lagos service gazetteer.",
        CaptureLocationInput,
        tool_capture_location,
    ),
    ToolSpec(
        "confirm_location",
        "Record whether the caller confirmed (true) or corrected (false) the captured location.",
        ConfirmLocationInput,
        tool_confirm_location,
    ),
    ToolSpec(
        "search_providers",
        "Find verified, active, currently available providers for a service near the caller's location, ranked by distance, rating and reliability.",
        SearchProvidersInput,
        tool_search_providers,
    ),
    ToolSpec(
        "check_provider_availability",
        "Check whether one provider is currently available and eligible to receive offers.",
        ProviderIdInput,
        tool_check_provider_availability,
    ),
    ToolSpec(
        "retrieve_provider_details",
        "Get public details for one provider (services, prices, rating, verification label, distance).",
        ProviderIdInput,
        tool_retrieve_provider_details,
    ),
    ToolSpec(
        "get_service_quote",
        "Get the stored price, ETA estimate and quote method for a provider's service. Never invent prices.",
        GetQuoteInput,
        tool_get_service_quote,
    ),
    ToolSpec(
        "create_service_request",
        "Create or update the pending service request for this call after the service type and location are known.",
        CreateServiceRequestInput,
        tool_create_service_request,
    ),
    ToolSpec(
        "record_caller_approval",
        "Record the caller's explicit approval or decline of a specific provider's quote BEFORE any booking offer is sent.",
        RecordApprovalInput,
        tool_record_caller_approval,
    ),
    ToolSpec(
        "send_provider_offer",
        "Create the booking (requires recorded caller approval) and send the job offer to the approved provider. Does NOT mean the provider accepted.",
        SendOfferInput,
        tool_send_provider_offer,
    ),
    ToolSpec(
        "accept_service_request",
        "Provider-only: the authenticated provider accepts their pending offer and sets an ETA.",
        AcceptRequestInput,
        tool_accept_service_request,
    ),
    ToolSpec(
        "decline_service_request",
        "Provider-only: the authenticated provider declines their pending offer; the booking falls back to the next provider.",
        DeclineRequestInput,
        tool_decline_service_request,
    ),
    ToolSpec(
        "track_service_request",
        "Return the truthful current status of the caller's booking (offer sent, provider accepted, en route, etc.).",
        TrackRequestInput,
        tool_track_service_request,
    ),
    ToolSpec(
        "cancel_service_request",
        "Cancel the caller's booking if it is not already completed or closed.",
        CancelRequestInput,
        tool_cancel_service_request,
    ),
    ToolSpec(
        "notify_caller",
        "Send the caller an SMS confirmation or update (simulated when Twilio is not configured).",
        NotifyCallerInput,
        tool_notify_caller,
    ),
    ToolSpec(
        "create_emergency_incident",
        "Create a high-priority emergency incident for the operations team. Without a configured live emergency destination this is a SIMULATED escalation; no emergency service is contacted.",
        EmergencyIncidentInput,
        tool_create_emergency_incident,
    ),
    ToolSpec(
        "update_emergency_location",
        "Attach the caller's location to the active emergency incident.",
        UpdateEmergencyLocationInput,
        tool_update_emergency_location,
    ),
    ToolSpec(
        "connect_emergency_services",
        "Request a live connection to emergency services for the active incident: reroute/transfer the caller's live call or place a call on the caller's behalf and bridge it to the caller. Only works when a live emergency destination is configured; otherwise it reports simulated mode and places no call. Does not mean the responder has answered yet.",
        ConnectEmergencyServicesInput,
        tool_connect_emergency_services,
    ),
    ToolSpec(
        "search_directory",
        "Look up a business or customer-support contact in ONECALL's contact directory. Use for requests like 'I need to talk to GTBank customer support'. Returns matching contacts with ids, labels, demo flags and stored phone numbers. Never invent a number or organisation that the directory does not contain.",
        SearchDirectoryInput,
        tool_search_directory,
    ),
    ToolSpec(
        "route_call_to_contact",
        "Route the caller's live call to a directory contact: either transfer/reroute the call or call the contact on the caller's behalf and bridge them. Only performs a live connection when call routing is enabled; otherwise reports simulated mode with no transfer. Success means the handoff was requested, not that the destination answered.",
        RouteCallToContactInput,
        tool_route_call_to_contact,
    ),
    ToolSpec(
        "send_information_sms",
        "Send the caller practical information by SMS (recipes, ingredients, short how-tos). Call first with the caller's query: a stored library entry may match (source='seed' or a previously generated 'llm_agent' entry). If found=false, the LLM agent should compose safe, concise content itself and call again with title, sms_body (ingredients and short steps, <= ~500 chars) and summary; the backend validates it, saves it to the SMS information library and sends it. Returns the stored summary and the truthful delivery status ('sent', 'simulated' or 'failed'). Never generate medical, legal, financial or safety-critical advice, and never claim a text was sent unless delivery='sent'.",
        SendInformationSmsInput,
        tool_send_information_sms,
    ),
    ToolSpec(
        "search_government_services",
        "Look up curated guides for government services (driver's licence, passport, NIN, TIN, CAC business registration) from the caller's words like 'I need a driver's licence' or 'renew my passport'. Returns matching guides with ids, documents, steps, official portal and a disclaimer. Never invent fees, documents, offices or timelines that are not in the stored guide.",
        SearchGovernmentServicesInput,
        tool_search_government_services,
    ),
    ToolSpec(
        "get_government_service",
        "Load the full stored guide (documents, steps, fee note, processing note, official portal URL) for one government service id. Sets it as the guide in context on this call.",
        GetGovernmentServiceInput,
        tool_get_government_service,
    ),
    ToolSpec(
        "send_government_checklist_sms",
        "Text the caller a concise checklist for the selected government service guide: required documents, first steps and the official portal URL, labelled '[ONECALL guide] ... Confirm details on the official portal.' Returns the truthful delivery status ('sent', 'simulated' or 'failed'). Never claim a text was sent unless delivery='sent'; if not sent, say the official URL and first step aloud.",
        SendGovernmentChecklistSmsInput,
        tool_send_government_checklist_sms,
    ),
    ToolSpec(
        "send_official_link_sms",
        "Text the caller just the official portal link and name of the selected government service guide. Returns truthful delivery status.",
        SendGovernmentChecklistSmsInput,
        tool_send_official_link_sms,
    ),
    ToolSpec(
        "send_directions_sms",
        "Text the caller directions to the assigned provider for their booking: provider name and address plus a Google Maps directions link and map pin (from their service location to the provider). Works once a provider has been assigned; otherwise returns an error and sends nothing. Returns the links and truthful delivery status.",
        BookingRefInput,
        tool_send_directions_sms,
    ),
    ToolSpec(
        "send_tracking_link_sms",
        "Text the caller the tracking link for their booking (live status page). Returns the URL and truthful delivery status.",
        BookingRefInput,
        tool_send_tracking_link_sms,
    ),
    ToolSpec(
        "get_caller_messages",
        "Read recent SMS the caller sent to the ONECALL number (for example a long address, landmark, ID number or detailed request they texted during the call). Use when the caller says they texted/sent you something, or when you need details they mentioned sending by SMS. Messages linked_to_this_call=true were sent during this call.",
        CallerMessagesInput,
        tool_get_caller_messages,
    ),
    ToolSpec(
        "escalate_to_human",
        "Queue a human operator escalation for an incident or booking that the automation cannot resolve.",
        EscalateToHumanInput,
        tool_escalate_to_human,
    ),
]

TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


class UnknownToolError(ToolError):
    pass


def openai_tool_schemas() -> list[dict[str, Any]]:
    return [spec.openai_schema() for spec in TOOL_SPECS]


def execute_tool(ctx: ToolContext, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate arguments and run a tool. Raises ``ToolError`` on failure."""
    spec = TOOLS.get(name)
    if spec is None:
        raise UnknownToolError("unknown_tool", f"Unknown tool: {name}")
    try:
        payload = spec.input_model.model_validate(arguments or {})
    except ValidationError as exc:
        raise ToolError("invalid_arguments", f"Invalid arguments for {name}: {exc.errors()[:3]}") from exc
    try:
        return spec.handler(ctx, payload)
    except ToolError:
        raise
    except dispatch.DispatchError as exc:
        raise ToolError(exc.code, exc.message) from exc


def execute_tool_safe(ctx: ToolContext, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return ``{"ok": True, "result": ...}`` or ``{"ok": False, "error": {...}}``."""
    try:
        return {"ok": True, "result": execute_tool(ctx, name, arguments)}
    except ToolError as exc:
        return {"ok": False, "error": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # pragma: no cover - defensive
        return {"ok": False, "error": {"code": "tool_failed", "message": str(exc)}}
