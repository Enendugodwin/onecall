"""Tests for live emergency connection: transfer (reroute) and bridge (outbound call)."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agent.orchestrator import guard_reply
from app.agent.tools import ToolContext
from app.config import Settings
from app.main import create_app
from app.models import (
    Call,
    Caller,
    Conversation,
    ConversationEvent,
    DispatchEvent,
    EmergencyIncident,
)
from app.seed import seed_demo
from app.services import emergency_connect
from app.services.emergency_connect import action_token, verify_action_token
from app.voice.signatures import compute_signature

from helpers import FakeTelephony, live_settings, start_call, state_of


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def live_app(settings, telephony: FakeTelephony | None = None, **overrides):
    s = live_settings(settings, **overrides)
    tel = telephony if telephony is not None else FakeTelephony()
    application = create_app(s, telephony_client=tel)
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    return application, s, tel


def setup_payload(call_sid: str, phone: str) -> dict:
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


def ws_say(ws, text: str) -> str:
    ws.send_json({"type": "prompt", "voicePrompt": text, "last": True})
    return read_reply(ws)


def incident_for_call(ctx, call_sid: str) -> EmergencyIncident:
    with ctx.session() as db:
        call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalar_one()
        incidents = db.execute(
            select(EmergencyIncident).where(EmergencyIncident.call_id == call.id)
        ).scalars().all()
        assert len(incidents) == 1
        incident = incidents[0]
        db.expunge(incident)
        return incident


def event_types(ctx, incident_id: str) -> list[str]:
    with ctx.session() as db:
        return [
            e.event_type
            for e in db.execute(
                select(DispatchEvent)
                .where(DispatchEvent.emergency_incident_id == incident_id)
                .order_by(DispatchEvent.created_at)
            ).scalars()
        ]


def query_twiml(client: TestClient, url: str, data: dict | None = None):
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    if data is None:
        return client.get(target)
    return client.post(target, data=data)


# ---------------------------------------------------------------------------
# Configuration & safety defaults
# ---------------------------------------------------------------------------
def test_config_resolution_and_destination_validation(settings):
    base = settings.model_copy(
        update={
            "emergency_connect_mode": "transfer",
            "emergency_destination_numbers": "+2348000000112, not-a-number, +15550100117 ,+2348000000112",
        }
    )
    assert base.emergency_destinations == ["+2348000000112", "+15550100117"]
    # Without Twilio credentials the live mode is refused and falls back to simulated.
    assert base.resolved_emergency_connect_mode == "simulated"
    assert base.emergency_live is False

    live = live_settings(base)
    assert live.resolved_emergency_connect_mode == "transfer"
    assert live.emergency_live is True

    no_phone = live.model_copy(update={"twilio_phone_number": ""})
    assert no_phone.resolved_emergency_connect_mode == "simulated"

    no_dest = live.model_copy(update={"emergency_destination_numbers": ""})
    assert no_dest.resolved_emergency_connect_mode == "simulated"

    bogus = live.model_copy(update={"emergency_connect_mode": "teleport"})
    assert bogus.resolved_emergency_connect_mode == "simulated"

    bridge = live.model_copy(update={"emergency_connect_mode": "bridge"})
    assert bridge.resolved_emergency_connect_mode == "bridge"


def test_default_demo_stays_simulated_and_places_no_handoff(client, ctx):
    assert ctx.settings.resolved_emergency_connect_mode == "simulated"
    assert ctx.telephony is None
    call_sid = f"CA-sim-{uuid4().hex[:8]}"
    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, "+234-800-555-1201"))
        reply = ws_say(ws, "My father is having difficulty breathing.")
        assert "112" in reply
        assert "simulated" in reply.lower()
    incident = incident_for_call(ctx, call_sid)
    assert incident.simulated is True
    assert incident.connect_mode == "simulated"
    assert incident.connect_status == "simulated"
    assert "emergency_connect_requested" not in event_types(ctx, incident.id)


def test_requested_live_mode_without_credentials_falls_back_to_simulated(settings):
    s = settings.model_copy(
        update={
            "emergency_connect_mode": "transfer",
            "emergency_destination_numbers": "+2348000000112",
            # no Twilio credentials on purpose
        }
    )
    application = create_app(s)
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1202")
    from helpers import say

    reply = say(ctx, ids, "My father is having difficulty breathing.")
    assert "simulated" in reply.lower()
    assert "has not contacted any emergency service" in reply.lower()
    state = state_of(ctx, ids)
    assert "pending_handoff" not in state
    with ctx.session() as db:
        incident = db.get(EmergencyIncident, state["emergency_incident_id"])
        assert incident.connect_mode == "simulated"
        assert incident.simulated is True


def test_action_tokens_are_scoped(settings):
    secret = settings.jwt_secret
    emergency_token = action_token(secret, "emergency", "entity-1")
    assert verify_action_token(secret, "emergency", "entity-1", emergency_token)
    assert not verify_action_token(secret, "route", "entity-1", emergency_token)
    assert not verify_action_token(secret, "emergency", "entity-2", emergency_token)
    assert not verify_action_token(secret, "emergency", "entity-1", "bad-token")
    assert emergency_connect.emergency_action_token(secret, "entity-1") == emergency_token


# ---------------------------------------------------------------------------
# Live transfer (reroute the caller's live call)
# ---------------------------------------------------------------------------
def test_live_transfer_emergency_handoff_and_dial_outcomes(settings, ctx=None):
    application, s, telephony = live_app(
        settings,
        emergency_connect_mode="transfer",
        emergency_destination_numbers="+2348000000112,+2348000000113",
        emergency_destination_label="Lagos Safety Desk",
        public_base_url="https://onecall.example.com",
    )
    ctx = application.state.ctx
    with TestClient(application) as client:
        # --- happy path: location asked first, then connect -------------------
        call_sid = f"CA-emt-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid, "+234-800-555-1203"))
            first = ws_say(ws, "My father is having difficulty breathing.")
            lowered = first.lower()
            assert "lagos safety desk" in lowered
            assert "where are you" in lowered
            assert "simulated" not in lowered
            assert "112" not in first

            second = ws_say(ws, "We are at Yaba.")
            lowered = second.lower()
            assert "yaba, lagos" in lowered
            assert "connecting you to lagos safety desk now" in lowered
            assert "simulated" not in lowered
            end_message = ws.receive_json()

        assert end_message["type"] == "end"
        handoff = json.loads(end_message["handoffData"])
        assert handoff == {"kind": "emergency", "incident_id": handoff["incident_id"], "mode": "transfer"}

        incident = incident_for_call(ctx, call_sid)
        assert incident.id == handoff["incident_id"]
        assert incident.connect_mode == "transfer"
        assert incident.connect_status == "requested"
        assert incident.simulated is False
        assert incident.connect_destination == "+2348000000112"
        assert incident.location_text == "Yaba, Lagos"
        assert "emergency_connect_requested" in event_types(ctx, incident.id)

        # Twilio requests the <Connect action> with HandoffData → <Dial> TwiML.
        action = client.post(
            "/twiml/connect-action",
            data={
                "CallSid": call_sid,
                "SessionStatus": "ended",
                "HandoffData": end_message["handoffData"],
            },
        )
        assert action.status_code == 200
        assert action.headers["content-type"].startswith("application/xml")
        root = ET.fromstring(action.text)
        dial = root.find("Dial")
        assert dial is not None
        numbers = [n.text for n in dial.findall("Number")]
        assert numbers == ["+2348000000112", "+2348000000113"]
        assert dial.attrib.get("callerId") == "+15550001111"
        assert dial.attrib.get("timeout") == "25"
        dial_action_url = dial.attrib["action"]
        assert "/twiml/dial-action?kind=emergency&id=" + incident.id in dial_action_url
        assert dial_action_url.startswith("https://onecall.example.com/twiml/dial-action")
        assert telephony.created == []  # transfer needs no outbound REST call

        with ctx.session() as db:
            refreshed = db.get(EmergencyIncident, incident.id)
            assert refreshed.connect_status == "dialing"
        assert "emergency_transfer_started" in event_types(ctx, incident.id)

        # Calls routed through the emergency path even when the URL is built for a different host
        # (TestClient requests https://onecall.example.com paths against the local app).
        done = query_twiml(
            client,
            dial_action_url,
            {"DialCallStatus": "completed", "DialCallDuration": "42", "CallSid": call_sid},
        )
        assert done.status_code == 200
        assert "The emergency call has ended" in done.text
        with ctx.session() as db:
            refreshed = db.get(EmergencyIncident, incident.id)
            assert refreshed.connect_status == "completed"
            completed_event = db.execute(
                select(DispatchEvent).where(
                    DispatchEvent.emergency_incident_id == incident.id,
                    DispatchEvent.event_type == "emergency_connect_completed",
                )
            ).scalars().one()
            assert completed_event.payload["duration_seconds"] == 42
            assert completed_event.payload["responder_answered"] is False

        # --- failure path: location given up front → immediate handoff --------
        call_sid2 = f"CA-emt2-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid2, "+234-800-555-1204"))
            reply = ws_say(ws, "My father is having difficulty breathing and we are at Yaba.")
            assert "connecting you to lagos safety desk now" in reply.lower()
            assert "simulated" not in reply.lower()
            end2 = ws.receive_json()
        assert end2["type"] == "end"
        handoff2 = json.loads(end2["handoffData"])
        incident2_id = handoff2["incident_id"]

        start = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid2, "SessionStatus": "ended", "HandoffData": end2["handoffData"]},
        )
        dial_url2 = ET.fromstring(start.text).find("Dial").attrib["action"]
        failed = query_twiml(
            client,
            dial_url2,
            {"DialCallStatus": "no-answer", "DialCallDuration": "0", "CallSid": call_sid2},
        )
        assert failed.status_code == 200
        assert "We could not connect you to Lagos Safety Desk" in failed.text
        assert "112" in failed.text
        with ctx.session() as db:
            refreshed2 = db.get(EmergencyIncident, incident2_id)
            assert refreshed2.connect_status == "failed"
            assert refreshed2.simulated is False
        assert "emergency_connect_failed" in event_types(ctx, incident2_id)

        # The operations API exposes the live-connection state of each incident.
        from helpers import login_headers

        ops = login_headers(client, "ops@onecall.demo")
        incidents = client.get("/api/ops/incidents", headers=ops).json()["incidents"]
        listed = next(i for i in incidents if i["id"] == incident2_id)
        assert listed["simulated"] is False
        assert listed["connect_mode"] == "transfer"
        assert listed["connect_status"] == "failed"
        assert listed["connect_status_label"] == "Connection failed"
        assert listed["connect_destination_masked"] == "**********0112"
        assert listed["simulation_label"] == "LIVE CALL TRANSFER · CONNECTION FAILED"


# ---------------------------------------------------------------------------
# Live bridge (ONECALL calls the destination on the caller's behalf)
# ---------------------------------------------------------------------------
def test_live_bridge_emergency_outbound_call_and_callbacks(settings):
    telephony = FakeTelephony()
    application, s, telephony = live_app(
        settings,
        telephony,
        emergency_connect_mode="bridge",
        emergency_destination_numbers="+2348000000112,+2348000000113",
        emergency_destination_label="Lagos Safety Desk",
        public_base_url="https://onecall.example.com",
    )
    ctx = application.state.ctx
    with TestClient(application) as client:
        call_sid = f"CA-emb-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid, "+234-800-555-1205"))
            reply = ws_say(ws, "My father is having difficulty breathing. We're in Yaba.")
            lowered = reply.lower()
            assert "i'm calling lagos safety desk for you now" in lowered
            assert "connecting them to you" in lowered
            assert "simulated" not in lowered
            end_message = ws.receive_json()
        handoff = json.loads(end_message["handoffData"])
        assert handoff["kind"] == "emergency" and handoff["mode"] == "bridge"
        incident_id = handoff["incident_id"]

        action = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid, "SessionStatus": "ended", "HandoffData": end_message["handoffData"]},
        )
        assert action.status_code == 200
        root = ET.fromstring(action.text)
        dial = root.find("Dial")
        assert dial is not None
        conference = dial.find("Conference")
        assert conference is not None
        room = conference.text
        assert room == "onecall_" + incident_id.replace("-", "")

        # ONECALL placed an outbound call to the first destination on the caller's behalf.
        assert len(telephony.created) == 1
        outbound = telephony.created[0]
        assert outbound["to"] == "+2348000000112"
        assert outbound["from_"] == "+15550001111"
        assert outbound["url"].startswith("https://onecall.example.com/twiml/responder?kind=emergency&id=" + incident_id)
        assert outbound["status_callback"].startswith("https://onecall.example.com/voice/connect-status?kind=emergency&id=" + incident_id)
        assert outbound["status_callback_events"] == ["initiated", "ringing", "answered", "completed"]

        with ctx.session() as db:
            incident = db.get(EmergencyIncident, incident_id)
            assert incident.connect_status == "dialing"
            assert incident.connect_call_sid == outbound["sid"]
            assert incident.connect_destination == "+2348000000112"
        assert "emergency_outbound_call_started" in event_types(ctx, incident_id)

        # --- token-protected responder TwiML ---------------------------------
        assert query_twiml(client, outbound["url"]).status_code == 200
        responder = query_twiml(client, outbound["url"])
        text = responder.text
        assert "Emergency call from ONECALL" in text
        assert "difficulty breathing" in text
        assert "Location: Yaba, Lagos" in text
        assert f">{room}</Conference>" in text
        tampered = outbound["url"].replace("token=", "token=x")
        assert query_twiml(client, tampered).status_code == 403
        # A token minted for another scope cannot open the responder TwiML.
        wrong_scope = s.public_origin + f"/twiml/responder?kind=route&id={incident_id}&token={action_token(s.jwt_secret, 'emergency', incident_id)}"
        # `route` scope requires a route entity; token scope mismatch still rejected
        assert query_twiml(client, wrong_scope).status_code == 403

        # --- responder answers → connected; call ends → completed ------------
        status_url = outbound["status_callback"]
        assert query_twiml(client, status_url, {"CallStatus": "in-progress", "CallSid": outbound["sid"]}).status_code == 204
        with ctx.session() as db:
            incident = db.get(EmergencyIncident, incident_id)
            assert incident.connect_status == "connected"
            assert incident.connected_at is not None
        assert "emergency_connect_connected" in event_types(ctx, incident_id)

        assert query_twiml(client, status_url, {"CallStatus": "completed", "CallSid": outbound["sid"]}).status_code == 204
        with ctx.session() as db:
            incident = db.get(EmergencyIncident, incident_id)
            assert incident.connect_status == "completed"
        assert "emergency_connect_completed" in event_types(ctx, incident_id)
        assert telephony.updated == []  # nobody needed redirecting

        # --- failure path: destination does not answer → caller is redirected --
        call_sid2 = f"CA-emb2-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid2, "+234-800-555-1206"))
            ws_say(ws, "My father is having difficulty breathing. We're in Yaba.")
            end2 = ws.receive_json()
        handoff2 = json.loads(end2["handoffData"])
        incident2_id = handoff2["incident_id"]
        client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid2, "SessionStatus": "ended", "HandoffData": end2["handoffData"]},
        )
        outbound2 = telephony.created[1]
        assert outbound2["to"] == "+2348000000112"
        assert query_twiml(client, outbound2["status_callback"], {"CallStatus": "no-answer"}).status_code == 204
        with ctx.session() as db:
            incident2 = db.get(EmergencyIncident, incident2_id)
            assert incident2.connect_status == "failed"
        assert "emergency_connect_failed" in event_types(ctx, incident2_id)
        # The caller (still in the conference) is redirected to the 112 fallback message.
        assert len(telephony.updated) == 1
        redirect = telephony.updated[0]
        assert redirect["call_sid"] == call_sid2
        assert "We could not connect you to Lagos Safety Desk" in redirect["twiml"]
        assert "112" in redirect["twiml"]

        # --- failure path: outbound call creation raises immediately ----------
        telephony.fail_create = "Twilio API unavailable"
        call_sid3 = f"CA-emb3-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid3, "+234-800-555-1207"))
            ws_say(ws, "My father is having difficulty breathing. We're in Yaba.")
            end3 = ws.receive_json()
        handoff3 = json.loads(end3["handoffData"])
        incident3_id = handoff3["incident_id"]
        failed = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid3, "SessionStatus": "ended", "HandoffData": end3["handoffData"]},
        )
        assert failed.status_code == 200
        assert "We could not connect you to Lagos Safety Desk" in failed.text
        assert "112" in failed.text
        with ctx.session() as db:
            incident3 = db.get(EmergencyIncident, incident3_id)
            assert incident3.connect_status == "failed"
            failed_event = db.execute(
                select(DispatchEvent).where(
                    DispatchEvent.emergency_incident_id == incident3_id,
                    DispatchEvent.event_type == "emergency_connect_failed",
                )
            ).scalars().one()
            assert "outbound call" in failed_event.message.lower()
        telephony.fail_create = None


def test_live_bridge_caller_hangup_cancels_outbound_leg(settings):
    telephony = FakeTelephony()
    application, s, telephony = live_app(
        settings,
        telephony,
        emergency_connect_mode="bridge",
        emergency_destination_numbers="+2348000000112",
        emergency_destination_label="Lagos Safety Desk",
    )
    ctx = application.state.ctx
    with TestClient(application) as client:
        call_sid = f"CA-embc-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid, "+234-800-555-1208"))
            ws_say(ws, "My father is having difficulty breathing. We're in Yaba.")
            end_message = ws.receive_json()
        handoff = json.loads(end_message["handoffData"])
        incident_id = handoff["incident_id"]
        action = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid, "SessionStatus": "ended", "HandoffData": end_message["handoffData"]},
        )
        dial_action_url = ET.fromstring(action.text).find("Dial").attrib["action"]
        outbound_sid = telephony.created[0]["sid"]

        # Caller hangs up while the destination is still ringing.
        ended = query_twiml(client, dial_action_url, {"DialCallStatus": "canceled", "CallSid": call_sid})
        assert ended.status_code == 200
        with ctx.session() as db:
            incident = db.get(EmergencyIncident, incident_id)
            assert incident.connect_status == "cancelled"
        assert "emergency_connect_cancelled" in event_types(ctx, incident_id)
        assert telephony.updated == [{"call_sid": outbound_sid, "twiml": None, "status": "canceled"}]


# ---------------------------------------------------------------------------
# Guard and signed webhooks
# ---------------------------------------------------------------------------
def test_guard_in_live_emergency_blocks_false_dispatch_claims(settings):
    application, s, _ = live_app(
        settings,
        emergency_connect_mode="transfer",
        emergency_destination_numbers="+2348000000112",
        emergency_destination_label="Lagos Safety Desk",
    )
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1209")
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db,
            settings=ctx.settings,
            conversation=conversation,
            call=call,
            caller=caller,
            sender=ctx.sender,
        )
        from app.agent.orchestrator import Orchestrator
        from app.agent.scripted import ScriptedAgent
        from app.agent import rules

        reply = ScriptedAgent(ctx.settings).start_emergency(
            tool_ctx, "My father is having difficulty breathing. We're in Yaba.", rules.detect_emergency("My father is having difficulty breathing.")
        )
        assert "connecting you to lagos safety desk now" in reply.lower()
        assert "simulat" not in reply.lower()
        assert conversation.state.get("pending_handoff", {}).get("mode") == "transfer"
        db.flush()

        guarded, reason = guard_reply(db, tool_ctx, "I have dispatched an ambulance to your location.")
        assert reason == "emergency_dispatch_claim_blocked"
        assert guarded == "I'm connecting you to Lagos Safety Desk now. Please stay on the line."
        assert "simulat" not in guarded.lower()

        ok, reason_ok = guard_reply(db, tool_ctx, reply)
        assert reason_ok is None
        assert ok == reply
        assert Orchestrator is not None


def test_signed_connect_action_with_handoff_data(settings):
    s = live_settings(
        settings,
        emergency_connect_mode="transfer",
        emergency_destination_numbers="+2348000000112",
        twilio_validate_signatures=True,
        public_base_url="https://onecall.example.com",
    )
    application = create_app(s, telephony_client=FakeTelephony())
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    ctx = application.state.ctx
    with ctx.session() as db:
        caller = Caller(phone="+234-800-555-1210")
        db.add(caller)
        db.flush()
        call = Call(twilio_call_sid="CA-signed-1", from_number=caller.phone, status="in_progress")
        db.add(call)
        db.flush()
        incident = emergency_connect_request(db, call, caller)
        incident_id = incident.id

    handoff_data = json.dumps({"kind": "emergency", "incident_id": incident_id, "mode": "transfer"})
    params = {"CallSid": "CA-signed-1", "SessionStatus": "ended", "HandoffData": handoff_data}
    url = "https://onecall.example.com/twiml/connect-action"
    signature = compute_signature(s.twilio_auth_token, url, params)
    with TestClient(application) as client:
        # Unsigned request is rejected even though it carries valid HandoffData.
        assert client.post("/twiml/connect-action", data=params).status_code == 403
        response = client.post("/twiml/connect-action", data=params, headers={"X-Twilio-Signature": signature})
        assert response.status_code == 200
        root = ET.fromstring(response.text)
        dial = root.find("Dial")
        assert dial is not None and dial.find("Number").text == "+2348000000112"
        with ctx.session() as db:
            assert db.get(EmergencyIncident, incident_id).connect_status == "dialing"


def emergency_connect_request(db, call: Call, caller: Caller) -> EmergencyIncident:
    """Create a live-mode incident and mark the connect request without a voice call."""
    from app.services import emergency as emergency_service
    from app.services import emergency_connect as ec

    incident = emergency_service.create_emergency_incident(
        db,
        kind="medical",
        description="difficulty breathing",
        caller_phone=caller.phone,
        call_id=call.id,
        connect_mode="transfer",
        guidance=["Call 112."],
    )
    return incident
