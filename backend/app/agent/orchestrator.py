"""Central ONECALL orchestrator.

Deterministic safety first (emergency rules run before the LLM), then the
configured dialogue engine (hosted LLM with tool calling, or the labelled
local scripted adapter), then a deterministic truthfulness guard on the reply.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from ..config import Settings
from ..enums import EMERGENCY_SIMULATION_NOTICE, EmergencyConnectMode
from ..events import EventHub
from ..models import Booking, Call, Caller, Conversation, ConversationEvent, EmergencyIncident
from ..services.notifications import NotificationSender, build_sender
from ..timeutil import utcnow
from . import rules
from .llm_agent import LLMAgent, LLMClient
from .scripted import ACCEPTED_STATUSES, ScriptedAgent
from .tools import ToolContext, ToolError

logger = logging.getLogger("onecall.orchestrator")

_ACCEPT_CLAIM_RE = re.compile(
    r"\b(has|have|already)\s+(accepted|confirmed)\b"
    r"|\baccepted\s+(your|the)\s+(request|booking|job|offer)\b"
    r"|\b(is|are)\s+(on\s+(the|its|their)\s+way|coming now|coming to|en route|heading (to|over))\b"
    r"|\bbooking\s+(is\s+)?confirmed\b"
    r"|\b(dispatched|sent)\s+(a|an|the)?\s*(mechanic|electrician|plumber|technician|tow truck|provider|driver)\b",
    re.IGNORECASE,
)

_EMERGENCY_SERVICE_RE = re.compile(
    r"\b(ambulance|police|fire\s*service|firefighters?|rescue\s*team|emergency\s*services?)\b",
    re.IGNORECASE,
)
_EMERGENCY_DISPATCH_RE = re.compile(
    r"\b(dispatched|on\s+(the|their)\s+way|is\s+coming|are\s+coming|notified|contacted|alerted|sent)\b",
    re.IGNORECASE,
)
_NEGATION_RE = re.compile(
    r"\b(not|never|no|hasn't|haven't|didn't|did not|has not|have not|cannot|can't|won't|will not)\b",
    re.IGNORECASE,
)


def guard_reply(db: Session, ctx: ToolContext, reply: str) -> tuple[str, str | None]:
    """Enforce truthful, safe replies regardless of which engine generated them.

    Returns ``(reply, override_reason)``.
    """
    original = reply
    text = (reply or "").strip()
    if not text:
        return "Sorry, could you say that again?", "empty_reply"

    state = ctx.state
    reason: str | None = None

    # 1) Never claim provider acceptance unless the database says so.
    if _ACCEPT_CLAIM_RE.search(text):
        booking: Booking | None = None
        if state.get("booking_id"):
            booking = db.get(Booking, state["booking_id"])
        accepted = booking is not None and booking.status in ACCEPTED_STATUSES
        if not accepted:
            reason = "acceptance_claim_without_db_event"
            if booking is not None and booking.status == "OFFERED_TO_PROVIDER":
                provider_name = booking.provider.business_name if booking.provider else "the provider"
                text = (
                    f"The request is still waiting for {provider_name} to confirm — they haven't accepted yet. "
                    "I'll let you know as soon as they respond."
                )
            else:
                text = "No provider has confirmed the request yet. I'll let you know as soon as they respond."

    # 2) Emergency replies. Simulated incidents must carry the simulation
    #    disclosure; live incidents must never claim a dispatch — only that
    #    ONECALL is connecting the caller to the configured destination.
    if state.get("flow") == "emergency":
        incident = (
            db.get(EmergencyIncident, state["emergency_incident_id"])
            if state.get("emergency_incident_id")
            else None
        )
        live_incident = bool(
            incident is not None
            and not incident.simulated
            and incident.connect_mode
            in (EmergencyConnectMode.TRANSFER, EmergencyConnectMode.BRIDGE)
        )
        if live_incident:
            claims_dispatch = bool(_EMERGENCY_DISPATCH_RE.search(text)) and not _NEGATION_RE.search(text)
            if claims_dispatch:
                label = ctx.settings.emergency_destination_label or "emergency services"
                reason = "emergency_dispatch_claim_blocked"
                if incident.connect_mode == EmergencyConnectMode.TRANSFER:
                    text = f"I'm connecting you to {label} now. Please stay on the line."
                else:
                    text = (
                        f"I'm calling {label} for you now and connecting them to you. "
                        "Please stay on the line."
                    )
        elif "simulat" not in text.lower():
            mentions_service = bool(_EMERGENCY_SERVICE_RE.search(text))
            claims_dispatch = bool(_EMERGENCY_DISPATCH_RE.search(text)) and not _NEGATION_RE.search(text)
            if mentions_service or claims_dispatch:
                reason = reason or "emergency_disclosure_missing"
                text = f"{text} {EMERGENCY_SIMULATION_NOTICE}"

    if text != original:
        logger.info("guard override conversation=%s reason=%s", ctx.conversation.id, reason)
    return text, reason


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        sender: NotificationSender | None = None,
        hub: EventHub | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.settings = settings
        self.sender = sender or build_sender(settings)
        self.hub = hub
        self.emit = hub.publish if hub is not None else None
        self.scripted = ScriptedAgent(settings)
        self._llm_client = llm_client
        self._llm_agent: LLMAgent | None = None
        if llm_client is not None or settings.effective_llm_mode == "openai":
            try:
                self._llm_agent = LLMAgent(settings, client=llm_client)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("LLM adapter unavailable, using scripted mode: %s", exc)
                self._llm_agent = None

    @property
    def llm_active(self) -> bool:
        return self._llm_agent is not None

    @property
    def mode(self) -> str:
        return "llm" if self.llm_active else "scripted"

    # ------------------------------------------------------------------
    def _record(
        self,
        db: Session,
        conversation: Conversation,
        role: str,
        text: str,
        meta: dict | None = None,
    ) -> None:
        db.add(
            ConversationEvent(
                conversation_id=conversation.id,
                role=role,
                text=text,
                meta=meta or {},
            )
        )
        db.flush()
        if self.emit is not None:
            try:
                self.emit(
                    {
                        "type": "conversation.message",
                        "conversation_id": conversation.id,
                        "role": role,
                        "text": text,
                    }
                )
            except Exception:  # pragma: no cover
                pass

    def handle_turn(
        self,
        db: Session,
        *,
        conversation: Conversation,
        call: Call,
        caller: Caller,
        text: str,
    ) -> str:
        utterance = (text or "").strip()
        if not utterance:
            return "Sorry, I didn't catch that. Could you say that again?"

        self._record(db, conversation, "caller", utterance)
        ctx = ToolContext(
            db=db,
            settings=self.settings,
            conversation=conversation,
            call=call,
            caller=caller,
            sender=self.sender,
            emit=self.emit,
        )
        state = ctx.state
        signal = rules.detect_emergency(utterance)

        reply: str | None = None

        # --- Deterministic emergency path: never waits for the LLM ---------
        if signal.emergency and state.get("flow") != "emergency":
            self._record(
                db,
                conversation,
                "system",
                f"emergency_rule_matched:{signal.kind}",
                {"matched": list(signal.matched)},
            )
            try:
                reply = self.scripted.start_emergency(ctx, utterance, signal)
            except Exception as exc:
                logger.exception("Emergency incident persistence failed: %s", exc)
                guidance = " ".join(rules.emergency_guidance(signal.kind)[:2])
                reply = (
                    f"{guidance} I've alerted our operations team. {EMERGENCY_SIMULATION_NOTICE} "
                    "Where are you right now?"
                )
        else:
            emergency_flow = state.get("flow") == "emergency"
            if self._llm_agent is not None and not emergency_flow and not state.get("_force_scripted"):
                try:
                    reply = self._llm_agent.handle(ctx, utterance)
                except Exception as exc:
                    logger.warning("LLM turn failed; falling back to scripted adapter: %s", exc)
                    self._record(db, conversation, "system", "llm_fallback", {"error": str(exc)[:300]})
                    reply = None
            if not reply:
                try:
                    reply = self.scripted.handle(ctx, utterance)
                except ToolError as exc:
                    self._record(db, conversation, "system", "tool_error", {"code": exc.code, "message": exc.message})
                    reply = (
                        "Sorry, I ran into a problem completing that step. "
                        "Could you tell me again what you need?"
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    logger.exception("Scripted dialogue failed: %s", exc)
                    self._record(db, conversation, "system", "dialogue_error", {"error": str(exc)[:300]})
                    reply = "Sorry, I ran into a problem on our side. Please try that again."

        safe_reply, override_reason = guard_reply(db, ctx, reply)
        meta = {"mode": self.mode}
        if override_reason:
            meta["guard_override"] = override_reason
        self._record(db, conversation, "agent", safe_reply, meta)
        conversation.updated_at = utcnow()
        db.flush()
        return safe_reply
