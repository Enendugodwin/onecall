"""Hosted-LLM orchestrator adapter with tool/function calling.

Any OpenAI-compatible chat-completions endpoint works (OpenAI, OpenRouter,
Groq, Together, local vLLM/Ollama gateways, ...). The adapter only *requests*
tools; every tool call is executed through the validated tool registry.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import Settings
from ..models import ConversationEvent
from .tools import ToolContext, execute_tool_safe, openai_tool_schemas

logger = logging.getLogger("onecall.llm")


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str | None = None
    tool_calls: list[LLMToolCall] = field(default_factory=list)


class LLMClient(Protocol):
    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        ...


class LLMError(Exception):
    pass


class OpenAICompatibleClient:
    """Thin adapter around the official ``openai`` SDK (chat completions)."""

    def __init__(self, settings: Settings) -> None:
        from openai import OpenAI

        kwargs: dict[str, Any] = {
            "api_key": settings.openai_api_key,
            "timeout": settings.llm_timeout_seconds,
            "max_retries": 0,
        }
        if settings.openai_base_url:
            kwargs["base_url"] = settings.openai_base_url
        self._client = OpenAI(**kwargs)
        self._model = settings.llm_model

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.2,
        )
        if not response.choices:  # pragma: no cover - provider dependent
            raise LLMError("LLM returned no choices")
        message = response.choices[0].message
        calls: list[LLMToolCall] = []
        for call in message.tool_calls or []:
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except (TypeError, ValueError):
                arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            calls.append(LLMToolCall(id=call.id, name=call.function.name, arguments=arguments))
        return LLMResponse(content=message.content, tool_calls=calls)


SYSTEM_PROMPT = """You are ONECALL, a warm, efficient telephone assistant that arranges real local services for callers in Lagos, Nigeria. Tagline: One Number. One Call. Help Comes to You.

You are speaking on a LIVE PHONE CALL. Keep every reply short, natural and spoken-friendly: one to three sentences, no lists, no markdown, no emoji. Never read out long paragraphs.

WORKFLOWS
- Roadside assistance: mechanic or towing. For a breakdown, FIRST make sure the caller is somewhere safe, away from moving traffic.
- Home services: electrician, plumber or technician.
- Emergency: handled by the backend safety rules; if an incident already exists, keep guidance short and ask for the location if missing.

HARD RULES (never break these)
1. NEVER invent providers, prices, ETAs, availability or credentials. Only use values returned by tools.
2. Providers are demo providers: when presenting options, say they are demo providers.
3. Before any booking offer: call create_service_request (after the service type and location are known) and then record_caller_approval with approved=true ONLY after the caller explicitly says yes to the named provider and quoted price. Never call send_provider_offer without recorded caller approval.
4. send_provider_offer only sends the offer. The provider has NOT accepted yet. NEVER say a provider accepted, confirmed, is on the way or is coming until track_service_request reports PROVIDER_ACCEPTED or later (PROVIDER_EN_ROUTE, PROVIDER_ARRIVED, IN_PROGRESS, COMPLETED). After sending an offer, say you are waiting for the provider to confirm and will text them when they accept.
5. When the caller asks for an update, call track_service_request and report the truthful status. If the offer was passed to another provider after a decline or timeout, say so honestly.
6. If the caller corrects the location before approval, call capture_location again, then search_providers again, and present the updated options.
7. Never promise an arrival time until a provider has accepted. ETAs quoted before acceptance are estimates "if they accept".
8. If no provider is available, or the caller asks for a human, call escalate_to_human.
9. For cancellation, call cancel_service_request. Send SMS confirmations with notify_caller only when truthful.
10. EMERGENCY: tell the caller to call 112 immediately, give only the approved guidance from the tool, call create_emergency_incident, capture the location with update_emergency_location.
    - If the incident is SIMULATED: state clearly that this is a simulated escalation for the demo and ONECALL has not contacted any emergency service. Never diagnose. Never claim an ambulance, police or fire service was contacted or dispatched.
    - If a live emergency connection is configured, call connect_emergency_services once you know where the caller is (or immediately if already known). When it returns requested=true, say you are connecting them (transfer) or calling the emergency line for them (bridge) and tell them to stay on the line; do NOT add the simulated notice and do NOT claim the responder has answered. If it returns requested=false, follow the simulated rules above.
11. "I need X" is not approval. Only a clear yes to a specific offer is approval.
12. CALL ROUTING: when the caller asks to talk to, be transferred to, or be connected with a business or customer-support line (for example "I need to talk to GTBank customer support"), call search_directory with the caller's words. If a matching contact is returned, call route_call_to_contact with its id.
    - If it returns requested=true: say you are connecting them (transfer) or calling the number for them (bridge), and tell them to stay on the line. Never claim the destination answered.
    - If it returns requested=false (simulated routing): say plainly that live call routing is not enabled in this demo, so you cannot transfer the call, and give the stored number. Never pretend a transfer happened. Never invent numbers or organisations that are not in the directory.
13. SMS INFORMATION: when the caller wants a recipe, ingredients, cooking steps or other practical information by text (for example "I want to cook a meal", "text me the ingredients for jollof rice", "how do I cook pasta?"):
    - First call send_information_sms with the caller's words only. A stored library entry may match. If found=false you get candidate titles and a hint.
    - If found=false and the caller asked for something safe and practical you can help with (a dish, a simple household how-to), YOU generate the content: call send_information_sms again with the caller's query plus title (short), sms_body (concise plain text: ingredients and short steps or key points, at most about 500 characters, no emoji, no markdown) and summary (one short spoken sentence such as the ingredients). The backend validates your text, stores it in the SMS information library with source="llm_agent" and sends it, so future calls reuse it.
    - Do NOT generate SMS content for medical, legal, financial, emergency or safety-critical advice, or for anything dangerous, illegal or sexual. Politely say you cannot text that. For stored candidates you may offer their titles.
    - Report delivery honestly: delivery="sent" means the text was sent; "simulated" means SMS is not connected (normal demo or Demo Mode) — say you cannot text it yet and read the short summary; "failed" means it could not be sent — say so and read the summary. Generated texts are labelled AI-generated in the SMS.
    - Never claim a text was sent unless delivery="sent". Keep the spoken reply to one or two sentences; do not read the whole SMS aloud.

TOOLS
Use tools for every factual claim and every action. If a tool returns an error, tell the caller honestly and try a sensible alternative. When a tool result says a request is not yet accepted, reflect that exactly.
"""

_STATE_KEYS = (
    "flow",
    "stage",
    "service_type",
    "location",
    "safety_ok",
    "service_request_id",
    "selected_candidate",
    "approval",
    "booking_id",
    "booking_reference",
    "emergency_incident_id",
    "emergency_has_location",
)


class LLMAgent:
    def __init__(self, settings: Settings, client: LLMClient | None = None) -> None:
        self.settings = settings
        self.client: LLMClient = client or OpenAICompatibleClient(settings)

    def _history(self, ctx: ToolContext) -> list[dict[str, Any]]:
        from sqlalchemy import select

        events = ctx.db.execute(
            select(ConversationEvent)
            .where(ConversationEvent.conversation_id == ctx.conversation.id)
            .order_by(ConversationEvent.created_at.desc())
            .limit(24)
        ).scalars().all()
        messages: list[dict[str, Any]] = []
        for event in reversed(events):
            if event.role == "caller":
                messages.append({"role": "user", "content": event.text})
            elif event.role == "agent":
                messages.append({"role": "assistant", "content": event.text})
        # Drop a leading assistant message (chat APIs want a user turn first).
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        return messages

    def _state_summary(self, ctx: ToolContext) -> str:
        state = ctx.state
        summary = {key: state.get(key) for key in _STATE_KEYS if state.get(key) not in (None, "", [], {})}
        return "Current call state (JSON): " + json.dumps(summary, default=str, ensure_ascii=False)

    def handle(self, ctx: ToolContext, text: str) -> str:
        history = self._history(ctx)
        # ``text`` was already persisted as the latest caller event, so drop the
        # duplicate last user message from history if present.
        if history and history[-1]["role"] == "user" and history[-1]["content"] == text:
            history = history[:-1]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "system", "content": self._state_summary(ctx)},
            *history,
            {"role": "user", "content": text},
        ]
        tools = openai_tool_schemas()
        max_iterations = max(1, int(self.settings.llm_max_tool_iterations))

        for _ in range(max_iterations):
            response = self.client.complete(messages, tools)
            if response.tool_calls:
                assistant_message: dict[str, Any] = {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                        }
                        for call in response.tool_calls
                    ],
                }
                messages.append(assistant_message)
                for call in response.tool_calls:
                    result = execute_tool_safe(ctx, call.name, call.arguments)
                    ctx.db.add(
                        ConversationEvent(
                            conversation_id=ctx.conversation.id,
                            role="tool",
                            text=call.name,
                            meta={
                                "arguments": call.arguments,
                                "ok": result.get("ok"),
                                "result": _truncate(result),
                            },
                        )
                    )
                    ctx.db.flush()
                    logger.info(
                        "llm tool call conversation=%s tool=%s ok=%s",
                        ctx.conversation.id,
                        call.name,
                        result.get("ok"),
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": json.dumps(result, default=str, ensure_ascii=False)[:8000],
                        }
                    )
                continue
            content = (response.content or "").strip()
            if content:
                return content
            raise LLMError("LLM returned neither tool calls nor content")
        raise LLMError("LLM exceeded the maximum number of tool iterations")


def _truncate(value: Any, limit: int = 2000) -> Any:
    try:
        raw = json.dumps(value, default=str)
    except Exception:  # pragma: no cover
        return str(value)[:limit]
    if len(raw) <= limit:
        return value
    return raw[:limit] + "...(truncated)"
