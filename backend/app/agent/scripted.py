"""Deterministic local conversation adapter ("scripted" mode).

This is the clearly labelled fallback used when no LLM API key is configured
(or when the LLM call fails). It drives the same backend tools and workflows
as the LLM orchestrator, so the complete service lifecycle works offline and
is fully testable. It is NOT presented as an LLM.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from ..config import Settings
from ..enums import EMERGENCY_SIMULATION_NOTICE, SERVICE_CATEGORY_MAP, SERVICE_LABELS, ServiceType
from ..models import Booking
from ..services import call_routing, government, knowledge
from ..services.location import extract_safety_affirmation, geocode_text
from . import rules
from .rules import EmergencySignal
from .tools import ToolContext, ToolError, execute_tool

logger = logging.getLogger("onecall.scripted")

# Phrases that mean "the caller texted us something during the call".
_CALLER_SMS_PHRASES = (
    "texted you",
    "texted the",
    "texted my",
    "i texted",
    "i've texted",
    "i have texted",
    "sent you a text",
    "sent a text",
    "sent you an sms",
    "sent an sms",
    "check your text",
    "check the text",
    "check my text",
    "check the sms",
    "check your sms",
    "from the sms",
    "from my sms",
    "my sms",
    "sms you",
)
_DIRECTIONS_PHRASES = (
    "direction",
    "directions",
    "map link",
    "map pin",
    "send me the map",
    "send the map",
    "send me a map",
    "how do i get there",
    "how do i get to",
    "how do i find the place",
    "where exactly is the provider",
)
_TRACKING_LINK_PHRASES = (
    "tracking link",
    "track link",
    "tracking url",
    "send me the link",
    "text me the link",
    "send the link",
    "text the link",
    "send me my tracking",
    "text me my tracking",
    "tracking page",
)
_SAVED_LOCATION_PHRASES = (
    "last location",
    "same location",
    "same place",
    "same area",
    "last time",
    "my usual location",
    "usual place",
    "saved location",
    "use my location",
    "my previous location",
)
_GOV_SEND_PHRASES = ("text", "send", "checklist", "sms", "link")
_GOV_LINK_ONLY_PHRASES = ("link", "portal", "website", "url")
_STATUS_PHRASES = ("status", "update", "did they accept", "have they accepted", "any news", "my booking", "my request")
_CROSS_CALL_BOOKING_PHRASES = (
    "my booking",
    "my request",
    "my last booking",
    "my latest booking",
    "my previous booking",
    "booking i made",
)

# Words that signal the caller wants information sent by SMS.
_INFO_TRIGGER_WORDS = (
    "cook",
    "cooking",
    "recipe",
    "recipes",
    "ingredient",
    "ingredients",
    "how do i make",
    "how to make",
    "how do i prepare",
    "how to prepare",
    "meal",
    "dish",
    "what do i need to make",
)
_INFO_SEND_WORDS = ("send me", "text me", "sms me", "send it", "text it", "send the")
# Explicit call-routing phrases (strong) vs. phrases that only count when a
# directory contact is recognised in the same utterance (weak).
_ROUTE_STRONG = (
    "transfer me",
    "transfer my call",
    "connect me",
    "put me through",
    "customer support",
    "customer care",
    "call centre",
    "call center",
    "helpline",
    "hotline",
    "route my call",
    "route me",
)
_ROUTE_WEAK = ("talk to", "talk with", "speak to", "speak with")
_HUMAN_WORDS = ("human", "real person", "operator", "speak to someone")

ACCEPTED_STATUSES = {
    "PROVIDER_ACCEPTED",
    "PROVIDER_EN_ROUTE",
    "PROVIDER_ARRIVED",
    "IN_PROGRESS",
    "COMPLETED",
}

_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


def voice_money(amount_minor: int | None, currency: str = "NGN") -> str:
    if amount_minor is None:
        return "a price the provider will confirm"
    amount = amount_minor / 100
    number = f"{int(amount):,}" if float(amount).is_integer() else f"{amount:,.2f}"
    unit = {"NGN": "naira", "USD": "dollars", "GBP": "pounds", "EUR": "euros"}.get(currency, currency)
    return f"{number} {unit}"


def _label(service_type: str) -> str:
    return SERVICE_LABELS.get(service_type, service_type.replace("_", " "))


class ScriptedAgent:
    """Rule-based telephone dialogue policy for ONECALL."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _call(ctx: ToolContext, name: str, **arguments: Any) -> dict:
        return execute_tool(ctx, name, arguments)

    # -- emergency ---------------------------------------------------------
    def _first_aid(self, kind: str) -> str:
        """Approved guidance without the 'call 112' line (used when connecting live)."""
        lines = [
            line
            for line in rules.emergency_guidance(kind)
            if rules.OFFICIAL_EMERGENCY_NUMBER not in line
        ]
        return " ".join(lines[:2])

    def _connect_phrase(self, mode: str, label: str) -> str:
        if mode == "transfer":
            return f"I'm connecting you to {label} now. Please stay on the line."
        return f"I'm calling {label} for you now and connecting them to you. Please stay on the line."

    def start_emergency(self, ctx: ToolContext, text: str, signal: EmergencySignal) -> str:
        state = ctx.state
        geo = geocode_text(text)
        if geo is not None:
            self._call(ctx, "capture_location", raw_text=text)
            state = ctx.state
        location = state.get("location") or {}
        incident = self._call(
            ctx,
            "create_emergency_incident",
            kind=signal.kind,
            description=text,
            location_text=location.get("location_text", ""),
            lat=location.get("lat"),
            lon=location.get("lon"),
        )
        self._call(
            ctx,
            "escalate_to_human",
            reason=f"Emergency incident ({signal.kind}) auto-escalated",
            incident_id=incident["id"],
        )
        state = ctx.state
        state["flow"] = "emergency"
        state["emergency_incident_id"] = incident["id"]
        state["emergency_kind"] = signal.kind
        state["emergency_has_location"] = bool(location.get("location_text"))
        state["stage"] = "emergency_active"
        ctx.save_state(state)

        live_mode = self.settings.resolved_emergency_connect_mode
        label = self.settings.emergency_destination_label or "emergency services"

        if live_mode != "simulated":
            # Live emergency connection is configured: connect now when the
            # location is already known, otherwise ask one essential question.
            first_aid = self._first_aid(signal.kind)
            prefix = f"{first_aid} " if first_aid else ""
            if location.get("location_text"):
                result = self._call(ctx, "connect_emergency_services", incident_id=incident["id"])
                if result.get("requested"):
                    return f"{prefix}{self._connect_phrase(result['mode'], result.get('label') or label)}"
            return f"{prefix}I'm going to connect you to {label}. First, where are you right now?"

        # Simulated escalation (default demo behaviour)
        guidance = rules.emergency_guidance(signal.kind)
        spoken = " ".join(guidance[:2])
        reply = f"{spoken} I've created a high-priority incident for our operations team. {EMERGENCY_SIMULATION_NOTICE}"
        if not location.get("location_text"):
            reply += " Where are you right now?"
        else:
            reply += f" I have your location as {location['location_text']}."
        return reply

    def _emergency_followup(self, ctx: ToolContext, text: str) -> str:
        state = ctx.state
        kind = state.get("emergency_kind", "general")
        guidance = rules.emergency_guidance(kind)
        live_mode = self.settings.resolved_emergency_connect_mode
        label = self.settings.emergency_destination_label or "emergency services"

        geo = geocode_text(text)
        captured_now = False
        if geo is not None and not state.get("emergency_has_location"):
            self._call(ctx, "capture_location", raw_text=text)
            self._call(ctx, "update_emergency_location", location_text=geo.location_text)
            state = ctx.state
            state["emergency_has_location"] = True
            state["location"] = {
                "raw_text": text,
                "location_text": geo.location_text,
                "lat": geo.lat,
                "lon": geo.lon,
                "confirmed": True,
            }
            ctx.save_state(state)
            captured_now = True

        if live_mode != "simulated":
            state = ctx.state
            first_aid = self._first_aid(kind)
            prefix = f"{first_aid} " if first_aid else ""
            if state.get("emergency_connect_requested"):
                return f"{prefix}Please stay on the line with {label}.".strip()
            result = self._call(ctx, "connect_emergency_services")
            loc_text = (ctx.state.get("location") or {}).get("location_text", "")
            recorded = (
                f"Thank you. I've recorded your location as {loc_text} and our operations team can see it. "
                if captured_now and loc_text
                else ""
            )
            if result.get("requested"):
                return f"{recorded}{prefix}{self._connect_phrase(result['mode'], result.get('label') or label)}"
            return (
                f"{recorded}{prefix}Please call {rules.OFFICIAL_EMERGENCY_NUMBER} directly now. "
                f"{EMERGENCY_SIMULATION_NOTICE}"
            )

        # Simulated escalation (default demo behaviour)
        if captured_now:
            loc_text = state.get("location", {}).get("location_text", geo.location_text if geo else "your area")
            return (
                f"Thank you. I've recorded your location as {loc_text} and our operations team can see it. "
                f"{guidance[0]} {EMERGENCY_SIMULATION_NOTICE}"
            )
        normalized = rules._normalize(text)
        if any(p in normalized for p in ("i'm safe", "im safe", "i am safe", "we are safe", "they are okay", "they're okay", "they are fine")):
            return (
                "Thank you for letting me know. Our operations team will still follow up on this incident. "
                f"If anyone is still in danger, call {rules.OFFICIAL_EMERGENCY_NUMBER} right now."
            )
        if not state.get("emergency_has_location"):
            if not rules.is_question(text) and len(normalized.split()) <= 8:
                return (
                    "I couldn't place that location. Please tell me the area or a nearby landmark, for example Lekki or Yaba. "
                    f"If there is immediate danger, call {rules.OFFICIAL_EMERGENCY_NUMBER} now."
                )
            return (
                f"{guidance[0]} Where are you right now? "
                "Our operations team has been alerted. " + EMERGENCY_SIMULATION_NOTICE
            )
        return (
            f"{guidance[0]} Our operations team has been alerted and can see your location as "
            f"{state.get('location', {}).get('location_text', 'provided')}. {EMERGENCY_SIMULATION_NOTICE}"
        )

    # -- information -------------------------------------------------------
    def _answer_info(self, ctx: ToolContext, intent: str) -> str:
        if intent == "clinic":
            return (
                "For a clinic appointment, our demo directory lists Demo Health Clinic in Yaba, Lagos. "
                "Healthcare booking isn't available yet, so this is demo information only."
            )
        return "That service isn't available in this demo yet."

    # -- personal-assistant memory ------------------------------------------
    @staticmethod
    def _wants_saved_location(text: str) -> bool:
        normalized = rules._normalize(text)
        return any(phrase in normalized for phrase in _SAVED_LOCATION_PHRASES)

    @staticmethod
    def _saved_location_dict(ctx: ToolContext) -> dict | None:
        caller = ctx.caller
        if caller.saved_lat is None or caller.saved_lon is None or not caller.saved_location_text:
            return None
        return {
            "raw_text": "saved location",
            "location_text": caller.saved_location_text,
            "lat": caller.saved_lat,
            "lon": caller.saved_lon,
            "confirmed": True,
        }

    # -- government service guides -------------------------------------------
    def _government_reply(self, ctx: ToolContext, service: dict) -> str:
        self._call(ctx, "get_government_service", service_id=service["id"])
        state = ctx.state
        state["flow"] = "government"
        state["stage"] = "gov_offer"
        ctx.save_state(state)
        docs = list(service.get("documents") or [])
        first = f" For example, you'll need: {docs[0]}." if docs else ""
        summary = (service.get("summary") or "").strip()
        agency = service.get("agency") or ""
        agency_phrase = f" It's handled by the {agency}." if agency else ""
        return (
            f"{summary}{agency_phrase}{first} I can text you the full checklist and the official link — "
            "just say 'text me the checklist'."
        )

    def _government_followup(self, ctx: ToolContext, text: str) -> str | None:
        state = ctx.state
        service_id = state.get("gov_service_id")
        if not service_id:
            return None
        normalized = rules._normalize(text)
        wants_send = any(word in normalized for word in _GOV_SEND_PHRASES) or rules.is_affirmative(text)
        if not wants_send:
            return None
        link_only = any(word in normalized for word in _GOV_LINK_ONLY_PHRASES) and "checklist" not in normalized and "document" not in normalized
        try:
            if link_only:
                result = self._call(ctx, "send_official_link_sms", service_id=service_id)
            else:
                result = self._call(ctx, "send_government_checklist_sms", service_id=service_id)
        except ToolError as exc:
            return f"I couldn't prepare that guide: {exc.message}"
        state = ctx.state
        state["flow"] = None
        state["stage"] = None
        ctx.save_state(state)
        name = result.get("service") or "that service"
        delivery = result.get("delivery")
        if delivery == "sent":
            if link_only:
                return f"Done — I've texted you the official link for {name}. Confirm details on the official portal before paying or travelling."
            return f"Done — I've texted you the {name} checklist with the official link. Confirm details on the official portal before paying or travelling."
        # Not sent (simulated or failed): read the essentials instead.
        if link_only:
            return f"I can't send a text right now. The official link for {name} is {result.get('official_url')}. Confirm details on the official portal."
        agency = result.get("agency") or ""
        agency_phrase = f" from the {agency}" if agency else ""
        docs = list(result.get("documents") or [])
        first_doc = f" You'll need: {docs[0]}." if docs else ""
        return (
            f"I can't send a text right now, so here's the short version for {name}{agency_phrase}.{first_doc} "
            f"Apply on the official portal at {result.get('official_url')}, and confirm all details there."
        )

    # -- SMS directions and tracking links ------------------------------------
    def _handle_directions_sms(self, ctx: ToolContext) -> str:
        try:
            result = self._call(ctx, "send_directions_sms")
        except ToolError as exc:
            if exc.code == "no_provider_assigned":
                return (
                    "No provider is assigned to your booking yet, so I don't have directions to send. "
                    "Once a provider accepts the job, I can text you the directions and a map link."
                )
            return (
                "I don't have a booking with a provider yet, so there are no directions to send. "
                "Once a provider is assigned, just ask me and I'll text you the directions."
            )
        name = result.get("provider_name") or "your provider"
        address = result.get("provider_address") or "the map pin"
        if result.get("delivery") == "sent":
            return f"Done — I've texted you directions to {name} at {address}, with a Google Maps link."
        return (
            f"I can't send a text right now, but {name} is at {address}. "
            f"Open this map link for directions: {result.get('directions_url')}"
        )

    def _handle_tracking_link_sms(self, ctx: ToolContext) -> str:
        try:
            result = self._call(ctx, "send_tracking_link_sms")
        except ToolError:
            return (
                "You don't have a booking to track yet. Once you book a provider, ask me and I'll text you a tracking link."
            )
        reference = result.get("reference") or "your booking"
        if result.get("delivery") == "sent":
            return f"Done — I've texted you the tracking link for {reference}. You can follow your provider's status there."
        return (
            f"I can't send a text right now. The tracking link for {reference} is {result.get('tracking_url')}."
        )

    # -- caller SMS sent during the call ---------------------------------------
    def _caller_sms_reply(self, ctx: ToolContext, text: str) -> str | None:
        normalized = rules._normalize(text)
        if not any(phrase in normalized for phrase in _CALLER_SMS_PHRASES):
            return None
        try:
            result = self._call(ctx, "get_caller_messages", limit=3)
        except ToolError:
            result = {"count": 0, "messages": []}
        messages = list(result.get("messages") or [])
        linked = [m for m in messages if m.get("linked_to_this_call")]
        pool = linked or messages
        if not pool:
            return (
                "I haven't received a text from your number yet. You can text the details to this same number "
                "while we're on the call, then tell me you've sent it."
            )
        body = (pool[0].get("body") or "").strip()
        geo = geocode_text(body) if body else None
        if geo is not None:
            self._call(ctx, "capture_location", raw_text=body)
            state = ctx.state
            state["location"]["confirmed"] = True
            ctx.save_state(state)
            if state.get("flow") == "service":
                stage = state.get("stage")
                if stage == "awaiting_location":
                    self._call(ctx, "confirm_location", confirmed=True)
                    return f"Got your text — I have your location as {geo.location_text}. " + self._present_options(ctx)
                if stage == "awaiting_safety":
                    return (
                        f"Got your text — I have your location as {geo.location_text}. "
                        "First, are you somewhere safe, away from moving traffic?"
                    )
            return (
                f"Got your text — I've saved your location as {geo.location_text}. "
                "Tell me what you need help with, for example a mechanic or an electrician."
            )
        return (
            "Thanks — I've got your text message and it's attached to this call. "
            "Tell me what you'd like me to do with it, or which area of Lagos it's near."
        )

    # -- SMS information library (recipes, etc.) ----------------------------
    def _looks_like_info_request(self, ctx: ToolContext, text: str) -> bool:
        normalized = rules._normalize(text)
        if any(word in normalized for word in _INFO_TRIGGER_WORDS):
            return True
        lookup = knowledge.lookup_knowledge(ctx.db, text)
        if lookup["matched"] is None:
            return False
        if any(word in normalized for word in _INFO_SEND_WORDS):
            return True
        # A bare dish name ("jollof rice") should also fetch its recipe.
        return not rules.detect_services(text) and len(normalized.split()) <= 5

    def _handle_info(self, ctx: ToolContext, text: str, *, awaiting_topic: bool = False) -> str:
        result = self._call(ctx, "send_information_sms", query=text)
        state = ctx.state
        if result.get("found"):
            state["flow"] = None
            state["stage"] = None
            ctx.save_state(state)
            return self._info_reply(result)
        candidates = list(result.get("candidates") or [])
        if candidates:
            state["flow"] = "info"
            state["stage"] = "awaiting_topic"
            ctx.save_state(state)
            if len(candidates) > 1:
                titles = ", ".join(candidates[:-1]) + f" or {candidates[-1]}"
            else:
                titles = candidates[0]
            lead = "I don't have that one yet." if awaiting_topic else "I can text you a recipe."
            return f"{lead} I have {titles}. Which one would you like?"
        state["flow"] = None
        state["stage"] = None
        ctx.save_state(state)
        return "I don't have information about that yet."

    @staticmethod
    def _info_reply(result: dict) -> str:
        title = result.get("title") or "that"
        delivery = result.get("delivery")
        summary = (result.get("summary") or "").strip()
        if delivery == "sent":
            return f"Done — I've texted you the {title} recipe with the ingredients and steps. Enjoy!"
        if delivery == "failed":
            return f"I couldn't send the text just now, but here are the ingredients for {title}: {summary}."
        return (
            "SMS delivery isn't connected in this demo, so I can't text it yet — "
            f"but here are the ingredients for {title}: {summary}."
        )

    # -- call routing to directory contacts --------------------------------
    @staticmethod
    def _route_intent(text: str) -> str | None:
        normalized = rules._normalize(text)
        if any(word in normalized for word in _HUMAN_WORDS):
            return None
        if any(phrase in normalized for phrase in _ROUTE_STRONG):
            return "strong"
        if any(phrase in normalized for phrase in _ROUTE_WEAK):
            return "weak"
        return None

    def _route_to_contact(self, ctx: ToolContext, contact: dict) -> str:
        result = self._call(ctx, "route_call_to_contact", contact_id=contact["id"])
        label = result.get("label") or contact.get("display_name") or "that line"
        if result.get("requested"):
            return self._connect_phrase(result["mode"], label)
        numbers = contact.get("phone_numbers") or []
        number_phrase = f" Their number is {numbers[0]}." if numbers else ""
        demo_phrase = " (demo entry)" if contact.get("is_demo") else ""
        return (
            f"I found {label} in the directory{demo_phrase}. Live call routing isn't enabled in this demo, "
            f"so I can't transfer your call.{number_phrase}"
        )

    # -- service workflow --------------------------------------------------
    def start_service(self, ctx: ToolContext, text: str, service_type: str) -> str:
        state = ctx.state
        existing_info = list(state.get("pending_info") or [])
        classified = rules.classify_request(text)
        for info in classified.info_intents:
            if info not in existing_info:
                existing_info.append(info)

        state.update(
            {
                "flow": "service",
                "service_type": service_type,
                "category": str(SERVICE_CATEGORY_MAP[service_type]),
                "description": text,
                "candidates": [],
                "selected_candidate": None,
                "service_request_id": None,
                "approval": None,
                "pending_info": existing_info,
            }
        )
        geo = geocode_text(text)
        if geo is not None:
            state["location"] = {
                "raw_text": text,
                "location_text": geo.location_text,
                "lat": geo.lat,
                "lon": geo.lon,
                "confirmed": True,
            }
        elif self._wants_saved_location(text) and self._saved_location_dict(ctx) is not None:
            state["location"] = self._saved_location_dict(ctx)
        else:
            state["location"] = None

        location = state.get("location") or {}
        location_text = location.get("location_text")
        if service_type in (ServiceType.MECHANIC, ServiceType.TOWING):
            state["stage"] = "awaiting_safety"
            ctx.save_state(state)
            if location_text:
                return (
                    f"Okay, a {_label(service_type)} near {location_text}. "
                    "First, are you somewhere safe, away from moving traffic?"
                )
            return (
                f"Okay, I can help arrange a {_label(service_type)}. "
                "First, are you somewhere safe, away from moving traffic?"
            )

        if location_text:
            state["stage"] = "ready"
            ctx.save_state(state)
            return "I can help with that. I have your location as " + location_text + ". " + self._present_options(ctx)

        state["stage"] = "awaiting_location"
        ctx.save_state(state)
        return (
            f"I can help arrange a {_label(service_type)}. Which area of Lagos are you in? "
            "For example, Yaba, Lekki, or Ikeja."
        )

    def _present_options(self, ctx: ToolContext) -> str:
        state = ctx.state
        location = state.get("location") or {}
        service_type = state.get("service_type")
        if not service_type:
            return "Tell me what kind of help you need, for example a mechanic or an electrician."
        if not location.get("lat"):
            return "Which area of Lagos are you in? For example, Yaba, Lekki, or Ikeja."

        result = self._call(ctx, "search_providers", service_type=service_type, limit=2)
        candidates = result.get("candidates") or []
        if not candidates:
            state = ctx.state
            state["stage"] = "no_provider"
            ctx.save_state(state)
            try:
                self._call(
                    ctx,
                    "escalate_to_human",
                    reason=f"No {service_type} provider available in {location.get('location_text', 'the area')}",
                )
            except ToolError:
                pass
            reply = (
                f"I couldn't find an available demo {_label(service_type)} in {location.get('location_text', 'your area')} "
                "right now. I've alerted a human coordinator to help."
            )
            return reply + self._flush_info(ctx)

        request = self._call(
            ctx,
            "create_service_request",
            service_type=service_type,
            description=state.get("description", ""),
            location_text=location.get("location_text", ""),
        )
        state = ctx.state
        state["service_request_id"] = request["service_request_id"]
        state["candidates"] = candidates
        state["selected_candidate"] = candidates[0]
        state["approval"] = None
        state["stage"] = "awaiting_approval"
        ctx.save_state(state)

        top = candidates[0]
        price = voice_money(top["amount_minor"], top["currency"])
        if top.get("quote_method") == "on_assessment":
            price_phrase = f"an inspection visit starting from {price}, with any extra work confirmed on site"
        else:
            price_phrase = price
        count = len(candidates)
        count_phrase = "one available demo provider" if count == 1 else f"{_NUMBER_WORDS.get(count, count)} available demo providers"
        reply = (
            f"I found {count_phrase} near {location.get('location_text', 'you')}. "
            f"{top['business_name']} can come for {price_phrase}, with an estimated arrival of about "
            f"{top['eta_minutes']} minutes if they accept. Should I send the request to {top['business_name']}?"
        )
        return reply + self._flush_info(ctx)

    def _flush_info(self, ctx: ToolContext) -> str:
        state = ctx.state
        pending = list(state.get("pending_info") or [])
        if not pending:
            return ""
        intent = pending.pop(0)
        state["pending_info"] = pending
        ctx.save_state(state)
        return " Also, " + self._answer_info(ctx, intent)

    def _awaiting_safety(self, ctx: ToolContext, text: str) -> str:
        state = ctx.state
        safety = extract_safety_affirmation(text)
        if safety is False or (safety is None and rules.is_negative(text)):
            return (
                "Please move to a safe place away from traffic if you can, and call 112 if you are in danger. "
                "Tell me when you're safe and I'll continue."
            )
        if safety is True:
            state["safety_ok"] = True
            location = state.get("location") or {}
            if location.get("lat") is not None:
                ctx.save_state(state)
                self._call(ctx, "confirm_location", confirmed=True)
                prefix = "Thanks. I have your location as " + location["location_text"] + ". "
                return prefix + self._present_options(ctx)
            state["stage"] = "awaiting_location"
            ctx.save_state(state)
            return "Thanks. Which area of Lagos are you in? For example, Lekki, Yaba, or Ikeja."
        return "Just to be sure — are you somewhere safe, away from moving traffic?"

    def _awaiting_location(self, ctx: ToolContext, text: str) -> str:
        geo = geocode_text(text)
        if geo is None and self._wants_saved_location(text):
            saved = self._saved_location_dict(ctx)
            if saved is not None:
                self._call(ctx, "capture_location", raw_text=saved["location_text"])
                state = ctx.state
                state["location"] = saved
                ctx.save_state(state)
                self._call(ctx, "confirm_location", confirmed=True)
                return f"Got it, {saved['location_text']} — your last location. " + self._present_options(ctx)
        if geo is None:
            return (
                "Sorry, I couldn't place that. Which area of Lagos are you in? "
                "For example, Lekki, Yaba, or Ikeja."
            )
        self._call(ctx, "capture_location", raw_text=text)
        self._call(ctx, "confirm_location", confirmed=True)
        state = ctx.state
        state["location"]["confirmed"] = True
        ctx.save_state(state)
        return f"Got it, {geo.location_text}. " + self._present_options(ctx)

    def _update_location_and_represent(self, ctx: ToolContext, text: str, geo) -> str:
        self._call(ctx, "capture_location", raw_text=text)
        self._call(ctx, "confirm_location", confirmed=True)
        state = ctx.state
        state["location"]["confirmed"] = True
        ctx.save_state(state)
        return f"No problem, I've updated your location to {geo.location_text}. " + self._present_options(ctx)

    def _awaiting_approval(self, ctx: ToolContext, text: str) -> str:
        state = ctx.state
        if rules.has_correction_marker(text):
            geo = geocode_text(text)
            current = (state.get("location") or {}).get("location_text")
            if geo is not None and geo.location_text != current:
                return self._update_location_and_represent(ctx, text, geo)

        candidate = state.get("selected_candidate")
        if not candidate or not state.get("service_request_id"):
            return self._present_options(ctx)

        price = voice_money(candidate["amount_minor"], candidate["currency"])
        if rules.is_negative(text):
            self._call(
                ctx,
                "record_caller_approval",
                service_request_id=state["service_request_id"],
                approved=False,
                provider_id=candidate["provider_id"],
            )
            state = ctx.state
            state["stage"] = "declined"
            state["flow"] = None
            ctx.save_state(state)
            return "No problem, I won't send the request. Is there anything else I can help with?"

        if rules.is_affirmative(text):
            self._call(
                ctx,
                "record_caller_approval",
                service_request_id=state["service_request_id"],
                approved=True,
                provider_id=candidate["provider_id"],
                amount_minor=candidate["amount_minor"],
                currency=candidate["currency"],
                eta_minutes=candidate["eta_minutes"],
            )
            offer = self._call(
                ctx,
                "send_provider_offer",
                service_request_id=state["service_request_id"],
                provider_id=candidate["provider_id"],
            )
            timeout = self.settings.offer_timeout_seconds
            return (
                f"Your request has been sent to {candidate['business_name']}. "
                f"They have {timeout} seconds to confirm — they haven't accepted yet. "
                "I'll send you a text as soon as they accept. You can ask me for an update at any time."
            )

        return (
            f"Just to confirm: should I send the request to {candidate['business_name']} for {price}? "
            "Please say yes or no."
        )

    def _awaiting_provider(self, ctx: ToolContext, text: str) -> str:
        state = ctx.state
        normalized = rules._normalize(text)

        if "cancel" in normalized and not any(
            p in normalized for p in ("don't cancel", "dont cancel", "do not cancel", "not cancel")
        ):
            return self._cancel_current_booking(ctx, "caller requested cancellation")

        # A brand-new service request can be started at any time.
        new_services = rules.detect_services(text)
        current_service = state.get("service_type")
        if new_services and (new_services[0] != current_service or "also" in normalized or "another" in normalized):
            if not state.get("booking_id"):
                return self.start_service(ctx, text, new_services[0])

        tracking = self._call(ctx, "track_service_request", booking_id=state.get("booking_id"))
        status = tracking["status"]
        reference = tracking["reference"]
        provider = tracking.get("provider_name") or "the provider"

        if status in ("PROVIDER_ACCEPTED", "PROVIDER_EN_ROUTE", "PROVIDER_ARRIVED", "IN_PROGRESS"):
            state = ctx.state
            state["stage"] = "booked"
            ctx.save_state(state)
            eta = tracking.get("eta_minutes")
            eta_phrase = f" They estimate arrival in about {eta} minutes." if eta else ""
            return (
                f"Good news — {provider} has accepted your request.{eta_phrase} "
                f"Your booking reference is {reference}. I've sent the confirmation to your phone."
                + self._flush_info(ctx)
            )
        if status == "COMPLETED":
            state = ctx.state
            state["stage"] = "booked"
            ctx.save_state(state)
            return f"Booking {reference} with {provider} is completed. Thank you for choosing ONECALL."

        if status == "OFFERED_TO_PROVIDER":
            sequence = tracking.get("offer_sequence") or 1
            state = ctx.state
            state["stage"] = "awaiting_provider"
            ctx.save_state(state)
            if sequence > 1:
                return (
                    f"The first provider didn't take the request, so I've offered it to {provider}. "
                    "They haven't confirmed yet. I'll let you know as soon as they respond."
                )
            return (
                f"The request is with {provider}, but they haven't confirmed yet. "
                "I'll let you know as soon as they respond."
            )

        if status == "EXPIRED":
            state = ctx.state
            state["stage"] = "no_provider"
            ctx.save_state(state)
            try:
                self._call(
                    ctx,
                    "escalate_to_human",
                    reason="No provider accepted the request after fallback",
                    booking_id=tracking["booking_id"],
                )
            except ToolError:
                pass
            return (
                f"I'm sorry, none of the available providers accepted the request. "
                f"I've alerted a human coordinator to help find someone. Your reference is {reference}."
            )
        if status == "CANCELLED":
            return f"Booking {reference} has been cancelled. No charge has been made."
        return f"Booking {reference} is currently {tracking['status_label']}."

    def _cancel_current_booking(self, ctx: ToolContext, reason: str) -> str:
        state = ctx.state
        try:
            result = self._call(ctx, "cancel_service_request", booking_id=state.get("booking_id"), reason=reason)
        except ToolError as exc:
            if exc.code == "booking_not_found":
                return "There is no active booking on this call to cancel."
            return f"I couldn't cancel that booking: {exc.message}"
        state = ctx.state
        state["stage"] = "cancelled"
        ctx.save_state(state)
        return f"Done — booking {result['reference']} has been cancelled. No charge has been made."

    # -- main entry point --------------------------------------------------
    def handle(self, ctx: ToolContext, text: str) -> str:
        state = ctx.state
        if state.get("flow") == "emergency":
            return self._emergency_followup(ctx, text)

        signal = rules.detect_emergency(text)
        if signal.emergency:
            return self.start_emergency(ctx, text, signal)

        normalized = rules._normalize(text)
        flow = state.get("flow")
        stage = state.get("stage")

        # Follow-up to a government guide ("text me the checklist").
        if flow == "government" and stage == "gov_offer":
            reply = self._government_followup(ctx, text)
            if reply is not None:
                return reply
            state = ctx.state
            state["flow"] = None
            state["stage"] = None
            ctx.save_state(state)

        if flow == "info" and stage == "awaiting_topic":
            return self._handle_info(ctx, text, awaiting_topic=True)

        # Caller texted something to the ONECALL number during the call.
        sms_reply = self._caller_sms_reply(ctx, text)
        if sms_reply is not None:
            return sms_reply

        # SMS directions / tracking link requests.
        if any(phrase in normalized for phrase in _DIRECTIONS_PHRASES):
            return self._handle_directions_sms(ctx)
        if any(phrase in normalized for phrase in _TRACKING_LINK_PHRASES):
            return self._handle_tracking_link_sms(ctx)

        # Personal-assistant memory: "any update on my booking?" on a later call.
        if (
            not state.get("booking_id")
            and any(phrase in normalized for phrase in _STATUS_PHRASES)
            and any(phrase in normalized for phrase in _CROSS_CALL_BOOKING_PHRASES)
        ):
            latest = (
                ctx.db.execute(
                    select(Booking)
                    .where(Booking.caller_id == ctx.caller.id)
                    .order_by(Booking.created_at.desc())
                )
                .scalars()
                .first()
            )
            if latest is not None:
                state["booking_id"] = latest.id
                state["booking_reference"] = latest.reference
                state["flow"] = "service"
                state["stage"] = "awaiting_provider"
                ctx.save_state(state)
                return self._awaiting_provider(ctx, text)
            return "I couldn't find a booking for your number yet. Tell me what you need and I can arrange it."

        # Directory call routing ("transfer me to GTBank customer support").
        route_intent = self._route_intent(text)
        if route_intent is not None:
            matches = call_routing.find_contacts(ctx.db, text)
            if matches:
                return self._route_to_contact(ctx, matches[0])
            if route_intent == "strong":
                return (
                    "I couldn't find that organisation in the contact directory. I can route calls to the "
                    "businesses listed there — for example GTBank customer support (demo entry)."
                )

        # SMS information requests ("I want to cook a meal", "text me the jollof recipe").
        if self._looks_like_info_request(ctx, text):
            return self._handle_info(ctx, text)

        # Government service guides ("I need a drivers license", "renew my passport").
        gov_matches = government.find_services(ctx.db, text, limit=1)
        if gov_matches and gov_matches[0].get("score", 0) >= 2:
            return self._government_reply(ctx, gov_matches[0])

        if flow == "service":
            if stage == "awaiting_safety":
                return self._awaiting_safety(ctx, text)
            if stage == "awaiting_location":
                return self._awaiting_location(ctx, text)
            if stage == "awaiting_approval":
                return self._awaiting_approval(ctx, text)
            if stage in ("awaiting_provider", "booked", "no_provider"):
                return self._awaiting_provider(ctx, text)
            if stage == "declined":
                # Fall through to handle a new request.
                stage = None

        if not normalized:
            return "Sorry, I didn't catch that. Could you say that again?"

        # Status question about an existing booking on this call.
        if state.get("booking_id") and any(phrase in normalized for phrase in _STATUS_PHRASES):
            state["flow"] = "service"
            state["stage"] = "awaiting_provider"
            ctx.save_state(state)
            return self._awaiting_provider(ctx, text)

        if "cancel" in normalized and state.get("booking_id"):
            return self._cancel_current_booking(ctx, "caller requested cancellation")

        if normalized in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening") or normalized.startswith(
            ("hi ", "hello ", "good morning", "good afternoon", "good evening")
        ):
            return (
                "Hello, you've reached ONECALL, your personal assistant. Tell me what you need — "
                "a mechanic, an electrician, a plumber, or a government service like a driver's licence or passport."
            )

        if any(p in normalized for p in ("what can you do", "how does this work", "what services", "help me understand")):
            return (
                "ONECALL is your personal assistant on one call: I book mechanics, towing, electricians, plumbers and "
                "technicians, share government service guides like driver's licences and passports, route you to "
                "businesses in my directory, text you checklists, directions, tracking links and recipes, and I can "
                "read details you text me during the call. What do you need?"
            )

        if any(p in normalized for p in ("human", "real person", "operator", "speak to someone")):
            try:
                self._call(ctx, "escalate_to_human", reason="Caller asked for a human", booking_id=state.get("booking_id"))
            except ToolError:
                pass
            return "I've alerted an ONECALL human coordinator. In this demo they'll see your request in the operations dashboard."

        classified = rules.classify_request(text)
        if classified.service_type:
            return self.start_service(ctx, text, classified.service_type)
        if classified.info_intents:
            return self._answer_info(ctx, classified.info_intents[0])

        return (
            "I can help with roadside assistance like a mechanic or towing, home services like an electrician, "
            "plumber or technician, or government guides like a driver's licence or passport. What do you need help with?"
        )
