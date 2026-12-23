"""Demo Mode: guided scenarios and an interactive in-browser call simulator.

Everything here drives the *real* backend — the same orchestrator, tools,
approval gates, dispatch engine, database, provider portal and operations
dashboard as live Twilio calls. What makes it "demo mode" is the edge:

* calls are synthetic (``direction="demo"``, fictional +1 555 01xx caller numbers)
* the demo sender records notifications as ``simulated`` and never texts anyone
* live call handoffs produced by the agent are suppressed — no real dialling

The endpoints are only mounted when ``settings.demo_mode`` is true.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Booking,
    Call,
    Caller,
    CallRoute,
    Conversation,
    ConversationEvent,
    EmergencyIncident,
    Notification,
    ProviderOffer,
    SmsMessage,
)
from ..enums import BookingStatus, OfferStatus
from ..timeutil import isoformat_utc, utcnow
from . import call_routing, dispatch, emergency, inbound_sms
from .audit import record_audit
from .dispatch import DispatchError
from .notifications import format_money

DEMO_GREETING = "Thanks for calling ONECALL. Tell me what you need help with."
DEMO_MODE_NOTICE = (
    "Demo Mode drives the real ONECALL backend with synthetic calls: no real phone call is placed, "
    "SMS are recorded as simulated, and live call handoffs are suppressed."
)


# ---------------------------------------------------------------------------
# Scenario catalogue
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    blurb: str
    tag: str
    steps: tuple[tuple[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "blurb": self.blurb,
            "tag": self.tag,
            "turns": sum(1 for kind, _ in self.steps if kind == "say"),
            "provider_actions": [kind for kind, _ in self.steps if kind.startswith("provider_")],
        }


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="roadside_rescue",
        title="Roadside rescue",
        blurb="Breakdown on Lekki-Epe Expressway → safety check → quote → approval → the provider accepts in the portal.",
        tag="Roadside",
        steps=(
            ("say", "My car just broke down around Lekki-Epe Expressway. I need someone to come and help."),
            ("say", "Yes, I'm safe."),
            ("say", "Yes, please."),
            ("provider_accept", 20),
            ("say", "Did they accept?"),
        ),
    ),
    Scenario(
        id="home_electrician",
        title="Electrician at Yaba",
        blurb="Home-service booking with Yaba Volt Electric: options, approval, acceptance, truthful update.",
        tag="Home services",
        steps=(
            ("say", "I need an electrician today at Yaba."),
            ("say", "Yes, please."),
            ("provider_accept", 20),
            ("say", "Any update?"),
        ),
    ),
    Scenario(
        id="provider_fallback",
        title="Provider declines → fallback",
        blurb="The first provider declines; ONECALL offers the job to the next ranked provider and confirms only after they accept.",
        tag="Resilience",
        steps=(
            ("say", "My car just broke down around Lekki-Epe Expressway."),
            ("say", "Yes, I'm safe."),
            ("say", "Yes, please."),
            ("provider_decline", "Busy with another job"),
            ("say", "Any update?"),
            ("provider_accept", 30),
            ("say", "Any update?"),
        ),
    ),
    Scenario(
        id="location_correction",
        title="Location correction",
        blurb="Caller corrects the location before approval; ONECALL searches again and offers a provider near the new place.",
        tag="Roadside",
        steps=(
            ("say", "My car broke down around Lekki-Epe Expressway."),
            ("say", "Yes, I'm safe."),
            ("say", "Actually, I'm in Yaba."),
            ("say", "Yes, please."),
            ("provider_accept", 25),
            ("say", "Any update?"),
        ),
    ),
    Scenario(
        id="emergency_simulated",
        title="Emergency (simulated)",
        blurb="Difficulty breathing → deterministic 112 guidance → high-priority simulated incident with the captured location.",
        tag="Emergency",
        steps=(
            ("say", "My father is having difficulty breathing."),
            ("say", "I'm in Yaba."),
        ),
    ),
    Scenario(
        id="multi_intent",
        title="One call, two needs",
        blurb="An electrician request and a clinic question handled in the same call without a menu.",
        tag="Extensibility",
        steps=(
            ("say", "I need an electrician today, and I also want to know where I can get a nearby clinic appointment."),
            ("say", "I'm in Yaba."),
        ),
    ),
    Scenario(
        id="bank_routing",
        title="Talk to GTBank customer support",
        blurb="Directory lookup for a business support line. In simulated routing mode ONECALL reads the stored demo number instead of transferring.",
        tag="Call routing",
        steps=(
            ("say", "I need to talk to GTBank customer support."),
        ),
    ),
    Scenario(
        id="recipe_sms",
        title="Recipe by SMS",
        blurb="Cooking help: ONECALL picks the recipe and prepares the text. Demo Mode records the SMS as simulated and reads the ingredients aloud.",
        tag="SMS info",
        steps=(
            ("say", "I want to cook a meal."),
            ("say", "Jollof rice."),
        ),
    ),
    Scenario(
        id="passport_renewal",
        title="Renew my passport",
        blurb="Personal assistant: requirements and steps for renewing a Nigerian passport from the curated guide, then the checklist and official link are prepared for SMS.",
        tag="Personal assistant",
        steps=(
            ("say", "I need to renew my passport."),
            ("say", "Text me the checklist."),
        ),
    ),
    Scenario(
        id="drivers_licence",
        title="Driver's licence guide",
        blurb="Personal assistant: how to apply for a Nigerian driver's licence from the curated guide, with the official FRSC portal prepared for SMS.",
        tag="Personal assistant",
        steps=(
            ("say", "I need a drivers license."),
            ("say", "Text me the link."),
        ),
    ),
    Scenario(
        id="provider_directions",
        title="Directions by SMS",
        blurb="After the provider accepts, ONECALL prepares Google Maps directions to the provider and reports the truthful SMS delivery status.",
        tag="SMS links",
        steps=(
            ("say", "My car just broke down around Lekki-Epe Expressway."),
            ("say", "Yes, I'm safe."),
            ("say", "Yes, please."),
            ("provider_accept", 20),
            ("say", "Please text me the directions."),
        ),
    ),
    Scenario(
        id="sms_address_while_on_call",
        title="Text a long address mid-call",
        blurb="The caller texts a full address to the ONECALL number during the call, then says it's sent — the assistant reads it from the call's SMS and finds providers there.",
        tag="SMS during call",
        steps=(
            ("say", "I need a plumber."),
            ("text", "24 Herbert Macaulay Way, Yaba, Lagos"),
            ("say", "I've texted you the address."),
            ("say", "Yes, please."),
        ),
    ),
)

_SCENARIO_MAP: dict[str, Scenario] = {scenario.id: scenario for scenario in SCENARIOS}


def list_scenarios() -> list[dict[str, Any]]:
    return [scenario.to_dict() for scenario in SCENARIOS]


def get_scenario(scenario_id: str) -> Scenario:
    scenario = _SCENARIO_MAP.get(scenario_id)
    if scenario is None:
        raise DispatchError("scenario_not_found", f"Unknown demo scenario: {scenario_id}", 404)
    return scenario


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    if len(phone) <= 4:
        return "****"
    return "*" * (len(phone) - 4) + phone[-4:]


def _next_fictional_phone(db: Session) -> str:
    """Allocate the next unused number in the reserved fictional +1 555 01xx range."""
    existing = set(
        db.execute(select(Caller.phone).where(Caller.phone.like("+155501%"))).scalars().all()
    )
    for index in range(100):
        candidate = f"+155501{index:02d}"
        if candidate not in existing:
            return candidate
    return f"+155501{secrets.randbelow(100):02d}"


def _load_demo_conversation(db: Session, session_id: str) -> Conversation:
    conversation = db.get(Conversation, session_id)
    if conversation is None or not (conversation.state or {}).get("demo_mode"):
        raise DispatchError(
            "demo_session_not_found",
            "Demo session not found. Start a new demo call.",
            404,
        )
    return conversation


def build_demo_summary(db: Session, conversation: Conversation) -> dict[str, Any]:
    """A compact, public-safe snapshot of what the backend now knows about this call."""
    state = conversation.state or {}
    booking = db.get(Booking, state["booking_id"]) if state.get("booking_id") else None
    incident = (
        db.get(EmergencyIncident, state["emergency_incident_id"])
        if state.get("emergency_incident_id")
        else None
    )
    route = db.execute(
        select(CallRoute)
        .where(CallRoute.conversation_id == conversation.id)
        .order_by(CallRoute.created_at.desc())
    ).scalars().first()

    pending_offer = None
    if booking is not None and booking.status == BookingStatus.OFFERED_TO_PROVIDER:
        offer = db.execute(
            select(ProviderOffer)
            .where(
                ProviderOffer.booking_id == booking.id,
                ProviderOffer.status == OfferStatus.SENT,
            )
            .order_by(ProviderOffer.sequence.desc())
        ).scalars().first()
        if offer is not None:
            pending_offer = {
                "offer_id": offer.id,
                "booking_id": booking.id,
                "provider_id": offer.provider_id,
                "provider_name": offer.provider.business_name if offer.provider else "",
                "amount_minor": offer.amount_minor,
                "amount_display": format_money(offer.amount_minor, offer.currency),
                "eta_minutes": offer.eta_minutes,
                "sequence": offer.sequence,
                "expires_at": isoformat_utc(offer.expires_at),
            }

    caller = db.get(Caller, state["caller_id"]) if state.get("caller_id") else None
    notifications: list[dict[str, Any]] = []
    if caller is not None:
        rows = db.execute(
            select(Notification)
            .where(Notification.to_address == caller.phone)
            .order_by(Notification.created_at.desc())
            .limit(4)
        ).scalars().all()
        notifications = [
            {
                "id": row.id,
                "status": row.status,
                "body": row.body,
                "created_at": isoformat_utc(row.created_at),
            }
            for row in rows
        ]

    inbound_sms_rows = db.execute(
        select(SmsMessage)
        .where(SmsMessage.conversation_id == conversation.id)
        .order_by(SmsMessage.created_at.desc())
        .limit(4)
    ).scalars().all()

    return {
        "demo": True,
        "flow": state.get("flow"),
        "stage": state.get("stage"),
        "booking": (
            dispatch.serialize_booking(db, booking, include_events=False, public=True)
            if booking is not None
            else None
        ),
        "incident": emergency.serialize_incident(incident) if incident is not None else None,
        "pending_offer": pending_offer,
        "route": call_routing.serialize_route(route) if route is not None else None,
        "notifications": notifications,
        "inbound_sms": [inbound_sms.serialize_sms(row) for row in inbound_sms_rows],
        "suppressed_handoff": state.get("demo_suppressed_handoff"),
    }


# ---------------------------------------------------------------------------
# Call lifecycle
# ---------------------------------------------------------------------------
def start_demo_call(ctx, *, scenario_id: str | None = None) -> dict[str, Any]:
    """Create a synthetic call + conversation and return its greeting."""
    with ctx.session() as db:
        phone = _next_fictional_phone(db)
        caller = Caller(phone=phone)
        db.add(caller)
        db.flush()
        call = Call(
            twilio_call_sid=f"CA-demo-{uuid4().hex[:12]}",
            from_number=phone,
            to_number="demo-mode",
            direction="demo",
            status="in_progress",
        )
        db.add(call)
        db.flush()
        conversation = Conversation(
            call_id=call.id,
            state={"caller_id": caller.id, "demo_mode": True, "demo_scenario": scenario_id},
        )
        db.add(conversation)
        db.flush()
        call.conversation_id = conversation.id
        record_audit(
            db,
            actor_type="demo",
            actor_id="demo-mode",
            action="demo_call_started",
            resource_type="call",
            resource_id=call.id,
            details={"scenario": scenario_id},
        )
        result = {
            "session_id": conversation.id,
            "call_id": call.id,
            "phone_masked": _mask_phone(phone),
            "greeting": DEMO_GREETING,
            "notice": DEMO_MODE_NOTICE,
        }
        event = {
            "type": "call.started",
            "call_id": call.id,
            "conversation_id": conversation.id,
            "from_masked": _mask_phone(phone),
            "demo": True,
        }
    ctx.emit(event)
    return result


def demo_say(ctx, session_id: str, text: str) -> dict[str, Any]:
    """Run one caller turn through the real orchestrator (with the demo sender)."""
    utterance = (text or "").strip()
    if not utterance:
        raise DispatchError("empty_message", "Say something as the caller first.", 422)
    suppressed = None
    with ctx.session() as db:
        conversation = _load_demo_conversation(db, session_id)
        call = db.get(Call, conversation.call_id)
        caller = db.get(Caller, (conversation.state or {}).get("caller_id"))
        if call is None or caller is None:
            raise DispatchError("demo_session_not_found", "Demo session is incomplete.", 404)
        if call.status != "in_progress":
            raise DispatchError(
                "demo_call_ended", "This demo call has ended. Start a new call.", 409
            )
        orchestrator = ctx.demo_orchestrator or ctx.orchestrator
        reply = orchestrator.handle_turn(
            db, conversation=conversation, call=call, caller=caller, text=utterance
        )
        state = dict(conversation.state or {})
        pending = state.pop("pending_handoff", None)
        if pending is not None:
            suppressed = pending
            state["demo_suppressed_handoff"] = pending
            db.add(
                ConversationEvent(
                    conversation_id=conversation.id,
                    role="system",
                    text="demo_handoff_suppressed",
                    meta=pending,
                )
            )
        conversation.state = state
        db.flush()
        summary = build_demo_summary(db, conversation)
    return {"reply": reply, "suppressed_handoff": suppressed, "summary": summary}


def demo_caller_text(ctx, session_id: str, body: str) -> dict[str, Any]:
    """Simulate the caller texting the ONECALL number during a demo call.

    Stores an SmsMessage linked to the demo call/conversation and appends a
    ``caller_sms`` conversation event, exactly like the real ``/twilio/sms``
    webhook does — except no real SMS is received or sent.
    """
    utterance = (body or "").strip()
    if not utterance:
        raise DispatchError("empty_message", "Text something as the caller first.", 422)
    with ctx.session() as db:
        conversation = _load_demo_conversation(db, session_id)
        call = db.get(Call, conversation.call_id)
        caller = db.get(Caller, (conversation.state or {}).get("caller_id"))
        if call is None or caller is None:
            raise DispatchError("demo_session_not_found", "Demo session is incomplete.", 404)
        if call.status != "in_progress":
            raise DispatchError("demo_call_ended", "This demo call has ended. Start a new call.", 409)
        result = inbound_sms.record_inbound_sms(
            db,
            from_number=caller.phone,
            to_number=call.to_number,
            body=utterance[:1600],
            provider_message_sid=f"SM-demo-{uuid4().hex[:12]}",
            allow_demo=True,
        )
    ctx.emit(
        {
            "type": "sms.received",
            "sms_id": result["id"],
            "call_id": result.get("call_id"),
            "conversation_id": result.get("conversation_id"),
            "linked_to_call": True,
            "demo": True,
        }
    )
    return {**result, "linked_to_call": True}


def demo_provider_action(
    ctx,
    session_id: str,
    *,
    action: str,
    eta_minutes: int | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Act as the provider for the currently open offer on a demo call.

    Uses the same ``accept_offer`` / ``decline_offer`` engine as the provider
    portal, with the offer's real provider identity, so the DB events are real.
    """
    with ctx.session() as db:
        conversation = _load_demo_conversation(db, session_id)
        call = db.get(Call, conversation.call_id)
        if call is None or call.status != "in_progress":
            raise DispatchError(
                "demo_call_ended", "This demo call has ended. Start a new call.", 409
            )
        state = conversation.state or {}
        booking = db.get(Booking, state["booking_id"]) if state.get("booking_id") else None
        if booking is None or booking.status != BookingStatus.OFFERED_TO_PROVIDER:
            raise DispatchError(
                "demo_no_pending_offer", "There is no open provider offer on this call.", 409
            )
        offer = db.execute(
            select(ProviderOffer)
            .where(
                ProviderOffer.booking_id == booking.id,
                ProviderOffer.status == OfferStatus.SENT,
            )
            .order_by(ProviderOffer.sequence.desc())
        ).scalars().first()
        if offer is None:
            raise DispatchError(
                "demo_no_pending_offer", "There is no open provider offer on this call.", 409
            )
        provider_name = offer.provider.business_name if offer.provider else "The provider"
        sender = ctx.demo_sender
        settings = ctx.settings

        if action == "accept":
            eta = int(eta_minutes or offer.eta_minutes)
            eta = max(5, min(240, eta))
            accepted = dispatch.accept_offer(
                db,
                offer.id,
                provider_id=offer.provider_id,
                eta_minutes=eta,
                note="Accepted in demo mode",
                timeout_seconds=settings.offer_timeout_seconds,
                emit=ctx.emit,
                sender=sender,
                public_base_url=settings.public_origin,
            )
            message = (
                f"{provider_name} accepted the job with an estimated arrival of "
                f"{accepted.eta_minutes} minutes."
            )
            record_audit(
                db,
                actor_type="demo",
                actor_id="demo-mode",
                action="demo_provider_accepted_offer",
                resource_type="booking",
                resource_id=accepted.id,
                details={"offer_id": offer.id, "eta_minutes": accepted.eta_minutes},
            )
        elif action == "decline":
            reason_text = (reason or "Not available right now").strip()[:240] or "Not available right now"
            result = dispatch.decline_offer(
                db,
                offer.id,
                provider_id=offer.provider_id,
                reason=reason_text,
                timeout_seconds=settings.offer_timeout_seconds,
                emit=ctx.emit,
                sender=sender,
                public_base_url=settings.public_origin,
            )
            next_offer = result.get("next_offer")
            if next_offer is not None:
                message = (
                    f"{provider_name} declined ({reason_text}). ONECALL offered the job to "
                    f"{next_offer.provider.business_name if next_offer.provider else 'the next provider'}."
                )
            else:
                message = f"{provider_name} declined ({reason_text}). No other provider was available."
            record_audit(
                db,
                actor_type="demo",
                actor_id="demo-mode",
                action="demo_provider_declined_offer",
                resource_type="booking",
                resource_id=booking.id,
                details={"offer_id": offer.id, "reason": reason_text},
            )
        else:
            raise DispatchError("invalid_action", "action must be 'accept' or 'decline'", 422)

        db.flush()
        summary = build_demo_summary(db, conversation)
    return {"ok": True, "message": message, "summary": summary}


def end_demo_call(ctx, session_id: str) -> dict[str, Any]:
    with ctx.session() as db:
        conversation = _load_demo_conversation(db, session_id)
        call = db.get(Call, conversation.call_id)
        if call is None:
            raise DispatchError("demo_session_not_found", "Demo session is incomplete.", 404)
        already_ended = call.status != "in_progress"
        if not already_ended:
            call.status = "completed"
            call.ended_at = utcnow()
            record_audit(
                db,
                actor_type="demo",
                actor_id="demo-mode",
                action="demo_call_ended",
                resource_type="call",
                resource_id=call.id,
                details={},
            )
        call_id = call.id
        summary = build_demo_summary(db, conversation)
        conversation_id = conversation.id
    if not already_ended:
        ctx.emit({"type": "call.ended", "call_id": call_id, "conversation_id": conversation_id})
    return {"ok": True, "ended": True, "summary": summary}


# ---------------------------------------------------------------------------
# Guided scenarios
# ---------------------------------------------------------------------------
def run_scenario(ctx, scenario_id: str) -> dict[str, Any]:
    """Run a complete scripted scenario server-side and return its transcript."""
    scenario = get_scenario(scenario_id)
    started = start_demo_call(ctx, scenario_id=scenario.id)
    session_id = started["session_id"]
    transcript: list[dict[str, Any]] = [
        {"role": "system", "text": f"Demo Mode · {scenario.title}", "at": isoformat_utc(utcnow())},
        {"role": "oncall", "text": started["greeting"], "at": isoformat_utc(utcnow())},
    ]
    for kind, value in scenario.steps:
        if kind == "say":
            transcript.append({"role": "caller", "text": str(value), "at": isoformat_utc(utcnow())})
            result = demo_say(ctx, session_id, str(value))
            transcript.append({"role": "oncall", "text": result["reply"], "at": isoformat_utc(utcnow())})
            if result.get("suppressed_handoff"):
                transcript.append(
                    {
                        "role": "system",
                        "text": "Demo safety: a live handoff was suppressed — no real call was placed.",
                        "at": isoformat_utc(utcnow()),
                    }
                )
        elif kind == "text":
            transcript.append({"role": "caller", "text": f"(texts ONECALL) {value}", "at": isoformat_utc(utcnow())})
            demo_caller_text(ctx, session_id, str(value))
            transcript.append(
                {
                    "role": "system",
                    "text": "SMS received by ONECALL (simulated in Demo Mode) and linked to this call.",
                    "at": isoformat_utc(utcnow()),
                }
            )
        elif kind == "provider_accept":
            result = demo_provider_action(ctx, session_id, action="accept", eta_minutes=int(value))
            transcript.append(
                {"role": "provider", "text": f"Demo provider action — {result['message']}", "at": isoformat_utc(utcnow())}
            )
        elif kind == "provider_decline":
            result = demo_provider_action(ctx, session_id, action="decline", reason=str(value))
            transcript.append(
                {"role": "provider", "text": f"Demo provider action — {result['message']}", "at": isoformat_utc(utcnow())}
            )
    ended = end_demo_call(ctx, session_id)
    return {
        "scenario": scenario.to_dict(),
        "session_id": session_id,
        "phone_masked": started["phone_masked"],
        "transcript": transcript,
        "summary": ended["summary"],
    }
