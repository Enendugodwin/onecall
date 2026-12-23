"""Tests for the hosted-LLM adapter, tool calling, fallback and reply guard."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import select

from app.agent.llm_agent import LLMResponse, LLMToolCall
from app.agent.orchestrator import guard_reply
from app.agent.tools import TOOLS, ToolContext, ToolError, execute_tool, openai_tool_schemas
from app.enums import BookingStatus, OfferStatus
from app.main import create_app
from app.models import Booking, Call, Caller, Conversation, ConversationEvent, ProviderOffer
from app.seed import seed_demo
from app.services import dispatch

from helpers import (
    drive_roadside_to_offer,
    offer_of,
    provider_by_name,
    say,
    start_call,
    state_of,
)

REQUIRED_TOOLS = {
    "classify_request",
    "detect_emergency",
    "capture_location",
    "confirm_location",
    "search_providers",
    "check_provider_availability",
    "retrieve_provider_details",
    "get_service_quote",
    "create_service_request",
    "send_provider_offer",
    "accept_service_request",
    "decline_service_request",
    "track_service_request",
    "cancel_service_request",
    "notify_caller",
    "create_emergency_incident",
    "escalate_to_human",
    "connect_emergency_services",
    "search_directory",
    "route_call_to_contact",
    "send_information_sms",
    "search_government_services",
    "get_government_service",
    "send_government_checklist_sms",
    "send_official_link_sms",
    "send_directions_sms",
    "send_tracking_link_sms",
    "get_caller_messages",
}


class CallbackClient:
    """Fake LLM client: ``fn(call_number, messages, tools) -> LLMResponse``."""

    def __init__(self, fn):
        self.fn = fn
        self.calls: list[tuple[list[dict], list[dict]]] = []

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        self.calls.append((messages, tools))
        return self.fn(len(self.calls), messages, tools)


def last_tool_result(messages: list[dict]) -> dict:
    for message in reversed(messages):
        if message.get("role") == "tool":
            return json.loads(message["content"])
    raise AssertionError("no tool result in messages")


def make_app(settings, llm_client):
    application = create_app(settings, llm_client=llm_client)
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    return application


def tool_events(ctx, conversation_id):
    with ctx.session() as db:
        events = db.execute(
            select(ConversationEvent)
            .where(ConversationEvent.conversation_id == conversation_id)
            .order_by(ConversationEvent.created_at.asc())
        ).scalars().all()
        return [(e.role, e.text, e.meta or {}) for e in events]


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------
def test_tool_registry_covers_required_tools_and_schemas():
    assert REQUIRED_TOOLS <= set(TOOLS)
    assert len(TOOLS) == 30
    schemas = openai_tool_schemas()
    assert len(schemas) == len(TOOLS)
    for schema in schemas:
        assert schema["type"] == "function"
        function = schema["function"]
        assert function["name"] in TOOLS
        assert function["description"]
        assert function["parameters"]["type"] == "object"
        assert "properties" in function["parameters"]


def test_tool_validation_errors():
    with pytest.raises(ToolError) as excinfo:
        execute_tool(None, "does_not_exist", {})  # type: ignore[arg-type]
    assert excinfo.value.code == "unknown_tool"
    with pytest.raises(ToolError) as excinfo:
        execute_tool(None, "detect_emergency", {})  # type: ignore[arg-type]
    assert excinfo.value.code == "invalid_arguments"
    with pytest.raises(ToolError) as excinfo:
        execute_tool(None, "search_providers", {"service_type": "mechanic", "limit": 50})  # type: ignore[arg-type]
    assert excinfo.value.code == "invalid_arguments"


def test_provider_only_tool_rejects_caller_context(ctx):
    ids = start_call(ctx)
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(db=db, settings=ctx.settings, conversation=conversation, call=call, caller=caller, sender=ctx.sender)
        with pytest.raises(ToolError) as excinfo:
            execute_tool(tool_ctx, "accept_service_request", {"offer_id": "anything"})
        assert excinfo.value.code == "forbidden"
        with pytest.raises(ToolError) as excinfo:
            execute_tool(tool_ctx, "decline_service_request", {"offer_id": "anything"})
        assert excinfo.value.code == "forbidden"


# ---------------------------------------------------------------------------
# LLM tool loop
# ---------------------------------------------------------------------------
def test_llm_tool_call_loop_executes_tools_and_returns_content(settings):
    def fn(n, messages, tools):
        if n == 1:
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="call_1",
                        name="classify_request",
                        arguments={"text": "my car broke down at Lekki-Epe Expressway"},
                    )
                ]
            )
        return LLMResponse(content="I can help with your car. First, are you somewhere safe, away from moving traffic?")

    fake = CallbackClient(fn)
    application = make_app(settings, fake)
    ctx = application.state.ctx
    assert ctx.orchestrator.mode == "llm"
    ids = start_call(ctx)
    reply = say(ctx, ids, "My car broke down at Lekki-Epe Expressway.")
    assert reply == "I can help with your car. First, are you somewhere safe, away from moving traffic?"
    assert len(fake.calls) == 2

    second_messages, schemas = fake.calls[1]
    assert {t["function"]["name"] for t in schemas} >= REQUIRED_TOOLS
    tool_messages = [m for m in second_messages if m.get("role") == "tool"]
    assert tool_messages and tool_messages[-1]["tool_call_id"] == "call_1"
    result = json.loads(tool_messages[-1]["content"])
    assert result["ok"] is True
    assert result["result"]["service_type"] == "mechanic"

    roles = [role for role, _, _ in tool_events(ctx, ids["conversation_id"])]
    assert "tool" in roles
    agent_events = [text for role, text, _ in tool_events(ctx, ids["conversation_id"]) if role == "agent"]
    assert agent_events[-1].startswith("I can help with your car")


def test_llm_failure_falls_back_to_scripted_adapter(settings):
    def fn(n, messages, tools):
        raise TimeoutError("provider timeout")

    application = make_app(settings, CallbackClient(fn))
    ctx = application.state.ctx
    ids = start_call(ctx)
    reply = say(ctx, ids, "My car just broke down around Lekki-Epe Expressway.")
    assert "are you somewhere safe" in reply.lower()
    events = tool_events(ctx, ids["conversation_id"])
    assert any(role == "system" and text == "llm_fallback" for role, text, _ in events)
    assert state_of(ctx, ids)["stage"] == "awaiting_safety"


def test_llm_exceeding_tool_iterations_falls_back(settings):
    def fn(n, messages, tools):
        return LLMResponse(
            tool_calls=[LLMToolCall(id=f"c{n}", name="classify_request", arguments={"text": "hello"})]
        )

    application = make_app(settings, CallbackClient(fn))
    ctx = application.state.ctx
    ids = start_call(ctx)
    reply = say(ctx, ids, "Hello")
    # Scripted adapter handles the greeting after the LLM gives up.
    assert "onecall" in reply.lower()


# ---------------------------------------------------------------------------
# Guard rails
# ---------------------------------------------------------------------------
def test_guard_blocks_false_acceptance_claim_from_llm(settings):
    def fn(n, messages, tools):
        return LLMResponse(
            content="Great news, the mechanic has accepted your request and is on his way."
        )

    application = make_app(settings, CallbackClient(fn))
    ctx = application.state.ctx
    ids = start_call(ctx)
    reply = say(ctx, ids, "My car broke down at Lekki-Epe Expressway.")
    lowered = reply.lower()
    assert "accepted" not in lowered
    assert "on his way" not in lowered
    assert "no provider has confirmed" in lowered
    agent_meta = [meta for role, _, meta in tool_events(ctx, ids["conversation_id"]) if role == "agent"]
    assert agent_meta[-1].get("guard_override") == "acceptance_claim_without_db_event"


def test_guard_blocks_false_emergency_dispatch_claim_from_llm(settings):
    def fn(n, messages, tools):
        return LLMResponse(content="I have dispatched an ambulance to you, help is on the way.")

    application = make_app(settings, CallbackClient(fn))
    ctx = application.state.ctx
    ids = start_call(ctx)
    # Emergency phrasing is caught by deterministic rules before the LLM runs.
    reply = say(ctx, ids, "My father is having difficulty breathing.")
    assert "112" in reply
    assert "simulated" in reply.lower()
    assert len([1 for role, _, _ in tool_events(ctx, ids["conversation_id"]) if role == "tool"]) == 0


def test_guard_allows_acceptance_claim_after_real_acceptance(ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0501")
    assert booking is not None
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db, settings=ctx.settings, conversation=conversation, call=call, caller=caller, sender=ctx.sender
        )
        claim = "Lekki Motorcare has accepted your request and is on the way."
        reply, reason = guard_reply(db, tool_ctx, claim)
        assert reason == "acceptance_claim_without_db_event"
        assert "has accepted" not in reply.lower()
        assert "on the way" not in reply.lower()
        assert "haven't accepted yet" in reply.lower()

        offer = db.get(ProviderOffer, state_of(ctx, ids)["offer_id"])
        dispatch.accept_offer(db, offer.id, provider_id=offer.provider_id)
        reply2, reason2 = guard_reply(db, tool_ctx, claim)
        assert reason2 is None
        assert reply2 == claim


def test_guard_appends_simulation_notice_for_emergency_reply(ctx):
    ids = start_call(ctx, phone="+234-800-555-0502")
    say(ctx, ids, "My father can't breathe.")
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db, settings=ctx.settings, conversation=conversation, call=call, caller=caller, sender=ctx.sender
        )
        reply, reason = guard_reply(db, tool_ctx, "An ambulance has been dispatched to your location.")
        assert reason == "emergency_disclosure_missing"
        assert "not contacted any emergency service" in reply.lower()
        assert "simulated" in reply.lower()

        guidance, reason2 = guard_reply(db, tool_ctx, "Please call 112 right now and stay on the line.")
        assert reason2 is None
        assert guidance == "Please call 112 right now and stay on the line."


def test_guard_handles_empty_reply(ctx):
    ids = start_call(ctx)
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db, settings=ctx.settings, conversation=conversation, call=call, caller=caller, sender=ctx.sender
        )
        reply, reason = guard_reply(db, tool_ctx, "   ")
        assert reason == "empty_reply"
        assert "say that again" in reply.lower()


# ---------------------------------------------------------------------------
# Backend enforcement against a misbehaving LLM
# ---------------------------------------------------------------------------
def test_llm_cannot_bypass_caller_approval(settings):
    state = {"n": 0}
    provider_holder = {}

    def fn(n, messages, tools):
        if n == 1:
            return LLMResponse(
                tool_calls=[LLMToolCall(id="c1", name="capture_location", arguments={"raw_text": "Lekki-Epe Expressway"})]
            )
        if n == 2:
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="c2",
                        name="create_service_request",
                        arguments={"service_type": "mechanic", "description": "car broke down"},
                    )
                ]
            )
        if n == 3:
            service_request_id = last_tool_result(messages)["result"]["service_request_id"]
            state["service_request_id"] = service_request_id
            # Skip record_caller_approval entirely - the backend must refuse.
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="c3",
                        name="send_provider_offer",
                        arguments={
                            "service_request_id": service_request_id,
                            "provider_id": provider_holder["id"],
                        },
                    )
                ]
            )
        result = last_tool_result(messages)
        state["offer_result"] = result
        return LLMResponse(content="Sorry, I need your approval before sending the request. Shall I send it?")

    application = make_app(settings, CallbackClient(fn))
    ctx = application.state.ctx
    provider_holder["id"] = provider_by_name(ctx, "Lekki Motorcare (Demo)").id
    ids = start_call(ctx)
    reply = say(ctx, ids, "My car broke down at Lekki-Epe Expressway.")
    assert "approval" in reply.lower()
    assert state["offer_result"]["ok"] is False
    assert state["offer_result"]["error"]["code"] == "caller_approval_required"
    with ctx.session() as db:
        assert db.execute(select(Booking)).scalars().all() == []
    tool_meta = [meta for role, text, meta in tool_events(ctx, ids["conversation_id"]) if role == "tool" and text == "send_provider_offer"]
    assert tool_meta and tool_meta[-1]["ok"] is False
    assert tool_meta[-1]["result"]["error"]["code"] == "caller_approval_required"
