"""Conversation Relay WebSocket protocol tests and live events WebSocket."""

from __future__ import annotations

import time
from uuid import uuid4

import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.models import AuditEvent, Call, Conversation, ConversationEvent, User

from helpers import login_headers


def setup_payload(call_sid: str, phone: str = "+234-800-555-0701", connection_type: str = "initial") -> dict:
    return {
        "type": "setup",
        "sessionId": f"VX-{call_sid}",
        "accountSid": "AC-test",
        "callSid": call_sid,
        "from": phone,
        "to": "+15550001111",
        "direction": "inbound",
        "callStatus": "ringing",
        "customParameters": {"callerNumber": phone},
        "connectionType": connection_type,
    }


def read_reply(ws) -> str:
    chunks: list[str] = []
    while True:
        message = ws.receive_json()
        if message.get("type") == "text":
            chunks.append(message.get("token", ""))
            if message.get("last"):
                break
    return "".join(chunks).strip()


def ws_say(ws, text: str, last: bool = True) -> str:
    ws.send_json({"type": "prompt", "voicePrompt": text, "last": last})
    return read_reply(ws)


def wait_for(predicate, timeout: float = 3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return predicate()


def call_by_sid(ctx, call_sid: str):
    with ctx.session() as db:
        return db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()


def events_for_call(ctx, call_sid: str) -> list[ConversationEvent]:
    with ctx.session() as db:
        call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()
        if call is None or not call.conversation_id:
            return []
        return list(
            db.execute(
                select(ConversationEvent)
                .where(ConversationEvent.conversation_id == call.conversation_id)
                .order_by(ConversationEvent.created_at.asc())
            ).scalars().all()
        )


def test_relay_call_lifecycle_and_clean_hangup(client, ctx):
    call_sid = f"CA-life-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0701"))
        reply = ws_say(ws, "My car just broke down around Lekki-Epe Expressway.")
        assert "somewhere safe" in reply.lower()

        call = wait_for(lambda: call_by_sid(ctx, call_sid))
        assert call is not None
        assert call.status == "in_progress"
        assert call.from_number == "+234-800-555-0701"
        assert call.conversation_id

        # Caller hangs up -> WebSocket closes.
    completed = wait_for(lambda: (lambda c: c if c and c.status == "completed" else None)(call_by_sid(ctx, call_sid)))
    assert completed is not None
    assert completed.ended_at is not None

    events = events_for_call(ctx, call_sid)
    roles = [e.role for e in events]
    assert roles.count("caller") == 1
    assert roles.count("agent") == 1
    assert events[0].text == "My car just broke down around Lekki-Epe Expressway."

    with ctx.session() as db:
        actions = set(db.execute(select(AuditEvent.action)).scalars().all())
        assert "call_started" in actions
        assert "call_ended" in actions


def test_partial_prompts_are_combined_into_one_turn(client, ctx):
    call_sid = f"CA-partial-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0702"))
        ws.send_json({"type": "prompt", "voicePrompt": "My car just broke down", "last": False})
        ws.send_json({"type": "prompt", "voicePrompt": "around Lekki-Epe", "last": False})
        ws.send_json({"type": "prompt", "voicePrompt": "Expressway.", "last": True})
        reply = read_reply(ws)
        assert "somewhere safe" in reply.lower()
        ws.send_json({"type": "prompt", "voicePrompt": "Yes, I'm safe.", "last": True})
        reply2 = read_reply(ws)
        assert "lekki motorcare" in reply2.lower()
    events = events_for_call(ctx, call_sid)
    caller_texts = [e.text for e in events if e.role == "caller"]
    assert caller_texts[0] == "My car just broke down around Lekki-Epe Expressway."
    assert len([e for e in events if e.role == "agent"]) == 2


def test_interrupt_is_recorded_and_conversation_continues(client, ctx):
    call_sid = f"CA-int-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0703"))
        ws_say(ws, "My car just broke down around Lekki-Epe Expressway.")
        ws.send_json(
            {"type": "interrupt", "utteranceUntilInterrupt": "Are you somewhere", "durationUntilInterruptMs": 420}
        )
        reply = ws_say(ws, "Yes, I'm safe.")
        assert "lekki motorcare" in reply.lower()
    events = events_for_call(ctx, call_sid)
    interrupts = [e for e in events if e.role == "system" and e.text == "caller_interrupted"]
    assert len(interrupts) == 1
    assert interrupts[0].meta["durationUntilInterruptMs"] == 420


def test_dtmf_one_confirms_offer(client, ctx):
    call_sid = f"CA-dtmf-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0704"))
        ws_say(ws, "My car just broke down around Lekki-Epe Expressway.")
        ws_say(ws, "Yes, I'm safe.")
        ws.send_json({"type": "dtmf", "digit": "1"})
        reply = read_reply(ws)
        assert "sent to lekki motorcare" in reply.lower()
        assert "haven't accepted yet" in reply.lower()


def test_malformed_and_error_messages_do_not_break_the_session(client):
    call_sid = f"CA-bad-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0705"))
        ws.send_text("this is not json")
        ws.send_json({"type": "error", "description": "Invalid message received"})
        ws.send_json({"type": "info", "name": "configUpdated", "value": {}})
        reply = ws_say(ws, "Hello")
        assert "onecall" in reply.lower()


def test_reconnect_reuses_existing_conversation(client, ctx):
    call_sid = f"CA-recon-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0706"))
        first = ws_say(ws, "My car just broke down around Lekki-Epe Expressway.")
        assert "somewhere safe" in first.lower()
    wait_for(lambda: (lambda c: c if c and c.status == "completed" else None)(call_by_sid(ctx, call_sid)))

    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-0706", connection_type="reconnect"))
        reply = ws_say(ws, "Yes, I'm safe.")
        # State survived the reconnect: we go straight to provider options.
        assert "lekki motorcare" in reply.lower()

    with ctx.session() as db:
        calls = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().all()
        assert len(calls) == 1
        conversations = db.execute(
            select(Conversation).where(Conversation.call_id == calls[0].id)
        ).scalars().all()
        assert len(conversations) == 1


def test_events_websocket_requires_auth_and_delivers_events(client, ctx):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/events"):
            pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/events?token=not-a-token"):
            pass

    ops_headers = login_headers(client, "ops@onecall.demo")
    token = ops_headers["Authorization"].split(" ", 1)[1]
    with client.websocket_connect(f"/ws/events?token={token}") as ws:
        hello = ws.receive_json()
        assert hello == {"type": "hello", "role": "operations"}
        ctx.hub.publish({"type": "dispatch_event", "event_type": "test_ping", "booking_id": None})
        event = ws.receive_json()
        assert event["type"] == "dispatch_event"
        assert event["event_type"] == "test_ping"


def test_events_websocket_filters_for_providers(client, ctx):
    headers = login_headers(client, "lekki.motorcare@onecall.demo")
    token = headers["Authorization"].split(" ", 1)[1]
    with ctx.session() as db:
        provider_id = db.execute(select(User).where(User.email == "lekki.motorcare@onecall.demo")).scalar_one().provider_id
    with client.websocket_connect(f"/ws/events?token={token}") as ws:
        hello = ws.receive_json()
        assert hello == {"type": "hello", "role": "provider"}
        ctx.hub.publish({"type": "dispatch_event", "provider_id": "someone-else", "event_type": "ignored"})
        ctx.hub.publish({"type": "dispatch_event", "provider_id": provider_id, "event_type": "offer_sent"})
        event = ws.receive_json()
        assert event["event_type"] == "offer_sent"
        assert event["provider_id"] == provider_id
