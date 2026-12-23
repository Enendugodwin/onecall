"""Tests for the contact directory and live call routing (transfer / bridge)."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import CallRoute, DispatchEvent, DirectoryContact
from app.seed import seed_demo
from app.services import call_routing

from helpers import (
    FakeTelephony,
    login_headers,
    live_settings,
    provider_login,
    say,
    start_call,
    state_of,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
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


def route_handoff_app(settings, telephony: FakeTelephony, **overrides):
    s = live_settings(
        settings,
        public_base_url="https://onecall.example.com",
        **overrides,
    )
    application = create_app(s, telephony_client=telephony)
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    return application, s


def query_twiml(client: TestClient, url: str, data: dict | None = None):
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    return client.get(target) if data is None else client.post(target, data=data)


def latest_route(ctx) -> CallRoute:
    with ctx.session() as db:
        route = db.execute(select(CallRoute).order_by(CallRoute.created_at.desc())).scalars().first()
        assert route is not None
        db.expunge(route)
        return route


def route_event_types(ctx, route_id: str) -> list[str]:
    with ctx.session() as db:
        return [
            e.event_type
            for e in db.execute(
                select(DispatchEvent)
                .where(DispatchEvent.call_route_id == route_id)
                .order_by(DispatchEvent.created_at)
            ).scalars()
        ]


# ---------------------------------------------------------------------------
# Directory lookup & validation
# ---------------------------------------------------------------------------
def test_directory_lookup_matches_aliases(ctx):
    with ctx.session() as db:
        matches = call_routing.find_contacts(db, "I need to talk to GTBank customer support")
        assert matches[0]["display_name"] == "GTBank Customer Support (Demo)"
        assert matches[0]["phone_numbers"] == ["+15550100117"]
        assert matches[0]["is_demo"] is True and matches[0]["active"] is True
        assert matches[0]["is_routable"] is True
        # Longer aliases outscore shorter ones.
        assert call_routing.find_contacts(db, "guaranty trust bank customer care")[0]["display_name"] == "GTBank Customer Support (Demo)"
        assert call_routing.find_contacts(db, "demo telecom customer care")[0]["display_name"] == "Demo Telecom Customer Care (Demo)"
        assert call_routing.find_contacts(db, "pizza place on the moon") == []
        assert call_routing.find_contacts(db, "") == []


def test_directory_phone_validation():
    assert call_routing.valid_phone_numbers(["+2348012345678", "+15550100117"])
    assert not call_routing.valid_phone_numbers([])
    assert not call_routing.valid_phone_numbers(["08012345678"])
    assert not call_routing.valid_phone_numbers(["+0123456789"])
    assert not call_routing.valid_phone_numbers(["+1 555 010 0117"])


# ---------------------------------------------------------------------------
# Simulated mode (default): no transfer, honest reply with stored number
# ---------------------------------------------------------------------------
def test_scripted_simulated_routing_reads_directory_number(ctx):
    ids = start_call(ctx, phone="+234-800-555-1301")
    reply = say(ctx, ids, "I need to talk to GTBank customer support.")
    lowered = reply.lower()
    assert "gtbank customer support (demo)" in lowered
    assert "isn't enabled" in lowered
    assert "+15550100117" in reply
    assert "connecting you" not in lowered
    state = state_of(ctx, ids)
    assert "pending_handoff" not in state
    with ctx.session() as db:
        assert db.execute(select(CallRoute)).scalars().all() == []


def test_scripted_strong_routing_with_unknown_contact(ctx):
    ids = start_call(ctx, phone="+234-800-555-1302")
    reply = say(ctx, ids, "Transfer me to customer care.")
    assert "couldn't find that organisation in the contact directory" in reply.lower()


def test_scripted_weak_talk_to_without_contact_still_books_service(ctx):
    ids = start_call(ctx, phone="+234-800-555-1303")
    reply = say(ctx, ids, "I need to talk to someone about my car, it broke down at Yaba.")
    assert "somewhere safe" in reply.lower()
    assert state_of(ctx, ids)["flow"] == "service"


def test_inactive_contact_is_not_routed(ctx):
    with ctx.session() as db:
        contact = db.execute(
            select(DirectoryContact).where(DirectoryContact.display_name == "GTBank Customer Support (Demo)")
        ).scalar_one()
        contact.active = False
        db.flush()
    ids = start_call(ctx, phone="+234-800-555-1304")
    reply = say(ctx, ids, "Transfer me to GTBank customer support.")
    assert "couldn't find that organisation" in reply.lower()


# ---------------------------------------------------------------------------
# Live transfer mode
# ---------------------------------------------------------------------------
def test_live_transfer_routes_call_and_reports_completion(settings):
    telephony = FakeTelephony()
    application, s = route_handoff_app(settings, telephony, call_routing_mode="transfer")
    ctx = application.state.ctx
    with TestClient(application) as client:
        call_sid = f"CA-rt-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid, "+234-800-555-1305"))
            reply = ws_say(ws, "I need to talk to GTBank customer support.")
            lowered = reply.lower()
            assert "connecting you to gtbank customer support (demo) now" in lowered
            assert "stay on the line" in lowered
            assert "isn't enabled" not in lowered
            end_message = ws.receive_json()
        assert end_message["type"] == "end"
        handoff = json.loads(end_message["handoffData"])
        assert handoff["kind"] == "route" and handoff["mode"] == "transfer"
        route_id = handoff["route_id"]

        route = latest_route(ctx)
        assert route.id == route_id
        assert route.label == "GTBank Customer Support (Demo)"
        assert route.destinations == ["+15550100117"]
        assert route.mode == "transfer" and route.status == "requested"
        assert route.caller_phone == "+234-800-555-1305"
        assert "call_route_requested" in route_event_types(ctx, route_id)

        action = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid, "SessionStatus": "ended", "HandoffData": end_message["handoffData"]},
        )
        assert action.status_code == 200
        dial = ET.fromstring(action.text).find("Dial")
        assert dial is not None
        assert [n.text for n in dial.findall("Number")] == ["+15550100117"]
        dial_url = dial.attrib["action"]
        assert f"/twiml/dial-action?kind=route&id={route_id}&token=" in dial_url
        with ctx.session() as db:
            assert db.get(CallRoute, route_id).status == "dialing"
        assert "call_route_dialing" in route_event_types(ctx, route_id)
        assert telephony.created == []  # transfer reroutes the caller's leg directly

        done = query_twiml(
            client,
            dial_url,
            {"DialCallStatus": "completed", "DialCallDuration": "65", "CallSid": call_sid},
        )
        assert done.status_code == 200
        with ctx.session() as db:
            refreshed = db.get(CallRoute, route_id)
            assert refreshed.status == "completed"
            assert refreshed.ended_at is not None
            completed = db.execute(
                select(DispatchEvent).where(
                    DispatchEvent.call_route_id == route_id,
                    DispatchEvent.event_type == "call_route_completed",
                )
            ).scalars().one()
            assert completed.payload["duration_seconds"] == 65
        assert "call_route_completed" in route_event_types(ctx, route_id)

        # --- destination does not answer → honest fallback with 112 --------
        call_sid2 = f"CA-rt2-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid2, "+234-800-555-1306"))
            ws_say(ws, "Transfer me to GTBank customer support.")
            end2 = ws.receive_json()
        handoff2 = json.loads(end2["handoffData"])
        route2_id = handoff2["route_id"]
        action2 = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid2, "SessionStatus": "ended", "HandoffData": end2["handoffData"]},
        )
        dial_url2 = ET.fromstring(action2.text).find("Dial").attrib["action"]
        failed = query_twiml(client, dial_url2, {"DialCallStatus": "no-answer", "CallSid": call_sid2})
        assert failed.status_code == 200
        assert "We could not connect you to GTBank Customer Support (Demo)" in failed.text
        assert "112" in failed.text
        with ctx.session() as db:
            assert db.get(CallRoute, route2_id).status == "failed"
        assert "call_route_failed" in route_event_types(ctx, route2_id)


# ---------------------------------------------------------------------------
# Live bridge mode (ONECALL calls the support line on the caller's behalf)
# ---------------------------------------------------------------------------
def test_live_bridge_routes_call_with_outbound_leg_and_status(settings):
    telephony = FakeTelephony()
    application, s = route_handoff_app(settings, telephony, call_routing_mode="bridge")
    ctx = application.state.ctx
    with TestClient(application) as client:
        call_sid = f"CA-rb-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid, "+234-800-555-1307"))
            reply = ws_say(ws, "I need to talk to GTBank customer support.")
            lowered = reply.lower()
            assert "i'm calling gtbank customer support (demo) for you now" in lowered
            assert "connecting them to you" in lowered
            end_message = ws.receive_json()
        handoff = json.loads(end_message["handoffData"])
        assert handoff["kind"] == "route" and handoff["mode"] == "bridge"
        route_id = handoff["route_id"]

        action = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid, "SessionStatus": "ended", "HandoffData": end_message["handoffData"]},
        )
        assert action.status_code == 200
        dial = ET.fromstring(action.text).find("Dial")
        room = dial.find("Conference").text
        assert room == "onecall_" + route_id.replace("-", "")

        assert len(telephony.created) == 1
        outbound = telephony.created[0]
        assert outbound["to"] == "+15550100117"
        assert outbound["from_"] == "+15550001111"
        assert outbound["url"].startswith("https://onecall.example.com/twiml/responder?kind=route&id=" + route_id)
        assert outbound["status_callback"].startswith(
            "https://onecall.example.com/voice/connect-status?kind=route&id=" + route_id
        )
        with ctx.session() as db:
            route = db.get(CallRoute, route_id)
            assert route.status == "dialing"
            assert route.outbound_call_sid == outbound["sid"]
            assert route.caller_call_sid == call_sid
        assert "call_route_outbound_started" in route_event_types(ctx, route_id)

        # Responder TwiML is token protected and announces the caller's request.
        responder = query_twiml(client, outbound["url"])
        assert responder.status_code == 200
        assert "Call from ONECALL. A caller would like to speak with GTBank Customer Support (Demo)." in responder.text
        assert f">{room}</Conference>" in responder.text
        assert query_twiml(client, outbound["url"].replace("token=", "token=wrong")).status_code == 403

        status_url = outbound["status_callback"]
        assert query_twiml(client, status_url, {"CallStatus": "in-progress"}).status_code == 204
        with ctx.session() as db:
            route = db.get(CallRoute, route_id)
            assert route.status == "connected" and route.connected_at is not None
        assert query_twiml(client, status_url, {"CallStatus": "completed"}).status_code == 204
        with ctx.session() as db:
            assert db.get(CallRoute, route_id).status == "completed"
        assert "call_route_connected" in route_event_types(ctx, route_id)
        assert "call_route_completed" in route_event_types(ctx, route_id)
        assert telephony.updated == []

        # --- destination busy → caller redirected to honest fallback --------
        call_sid2 = f"CA-rb2-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid2, "+234-800-555-1308"))
            ws_say(ws, "I need to talk to GTBank customer support.")
            end2 = ws.receive_json()
        handoff2 = json.loads(end2["handoffData"])
        route2_id = handoff2["route_id"]
        client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid2, "SessionStatus": "ended", "HandoffData": end2["handoffData"]},
        )
        outbound2 = telephony.created[1]
        assert query_twiml(client, outbound2["status_callback"], {"CallStatus": "busy"}).status_code == 204
        with ctx.session() as db:
            assert db.get(CallRoute, route2_id).status == "failed"
        assert telephony.updated[-1]["call_sid"] == call_sid2
        assert "GTBank Customer Support (Demo)" in telephony.updated[-1]["twiml"]
        assert "112" in telephony.updated[-1]["twiml"]
        assert "call_route_failed" in route_event_types(ctx, route2_id)

        # --- outbound call cannot even be created ----------------------------
        telephony.fail_create = "Twilio unavailable"
        call_sid3 = f"CA-rb3-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid3, "+234-800-555-1309"))
            ws_say(ws, "I need to talk to GTBank customer support.")
            end3 = ws.receive_json()
        handoff3 = json.loads(end3["handoffData"])
        failed = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid3, "SessionStatus": "ended", "HandoffData": end3["handoffData"]},
        )
        assert failed.status_code == 200
        assert "We could not connect you to GTBank Customer Support (Demo)" in failed.text
        with ctx.session() as db:
            assert db.get(CallRoute, handoff3["route_id"]).status == "failed"
        telephony.fail_create = None

        # --- caller hangs up while the destination is ringing ----------------
        call_sid4 = f"CA-rb4-{uuid4().hex[:8]}"
        with client.websocket_connect("/ws/relay") as ws:
            ws.send_json(setup_payload(call_sid4, "+234-800-555-1310"))
            ws_say(ws, "I need to talk to GTBank customer support.")
            end4 = ws.receive_json()
        handoff4 = json.loads(end4["handoffData"])
        route4_id = handoff4["route_id"]
        action4 = client.post(
            "/twiml/connect-action",
            data={"CallSid": call_sid4, "SessionStatus": "ended", "HandoffData": end4["handoffData"]},
        )
        dial_url4 = ET.fromstring(action4.text).find("Dial").attrib["action"]
        outbound4 = telephony.created[-1]
        cancel = query_twiml(client, dial_url4, {"DialCallStatus": "canceled", "CallSid": call_sid4})
        assert cancel.status_code == 200
        with ctx.session() as db:
            assert db.get(CallRoute, route4_id).status == "cancelled"
        assert telephony.updated[-1] == {"call_sid": outbound4["sid"], "twiml": None, "status": "canceled"}
        assert "call_route_cancelled" in route_event_types(ctx, route4_id)


# ---------------------------------------------------------------------------
# Configuration & operations API
# ---------------------------------------------------------------------------
def test_call_routing_config_resolution(settings):
    base = settings.model_copy(update={"call_routing_mode": "bridge"})
    assert base.resolved_call_routing_mode == "simulated"  # no Twilio credentials
    assert live_settings(base).resolved_call_routing_mode == "bridge"
    assert live_settings(base.model_copy(update={"call_routing_mode": "transfer"})).resolved_call_routing_mode == "transfer"
    assert live_settings(base.model_copy(update={"call_routing_mode": "bogus"})).resolved_call_routing_mode == "simulated"


def test_operations_directory_knowledge_routes_api(client, ctx):
    ops = login_headers(client, "ops@onecall.demo")
    directory = client.get("/api/ops/directory", headers=ops)
    assert directory.status_code == 200
    contacts = directory.json()["contacts"]
    assert len(contacts) == 3
    gtbank = next(c for c in contacts if c["display_name"] == "GTBank Customer Support (Demo)")
    assert gtbank["phone_numbers"] == ["+15550100117"]
    assert gtbank["is_demo"] is True and gtbank["is_routable"] is True

    updated = client.patch(
        f"/api/ops/directory/{gtbank['id']}",
        headers=ops,
        json={"phone_numbers": ["+2348012345678"], "description": "Updated test number"},
    )
    assert updated.status_code == 200
    assert updated.json()["phone_numbers"] == ["+2348012345678"]

    invalid = client.patch(
        f"/api/ops/directory/{gtbank['id']}", headers=ops, json={"phone_numbers": ["08012345678"]}
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "invalid_phone_numbers"

    missing = client.patch("/api/ops/directory/nope", headers=ops, json={"active": False})
    assert missing.status_code == 404
    assert missing.json()["code"] == "contact_not_found"

    knowledge = client.get("/api/ops/knowledge", headers=ops)
    assert knowledge.status_code == 200
    entries = knowledge.json()["entries"]
    assert len(entries) == 6
    assert {e["slug"] for e in entries} >= {"jollof-rice", "pancakes", "egusi-soup"}
    assert all(e["is_demo"] is True for e in entries)

    routes = client.get("/api/ops/routes", headers=ops)
    assert routes.status_code == 200 and routes.json()["routes"] == []
    overview = client.get("/api/ops/overview", headers=ops).json()
    assert overview["active_routes"] == 0

    audit = client.get("/api/ops/audit", headers=ops).json()["events"]
    assert any(e["action"] == "directory_contact_updated" for e in audit)

    provider = provider_login(client, "lekki.motorcare")
    assert client.get("/api/ops/directory", headers=provider).status_code == 403
    assert client.patch(f"/api/ops/directory/{gtbank['id']}", headers=provider, json={"active": False}).status_code == 403


def test_health_reports_connection_modes(client, ctx):
    health = client.get("/api/health").json()
    assert health["emergency_connect_mode"] == "simulated"
    assert health["call_routing_mode"] == "simulated"
    assert health["emergency_mode"] == "simulated"
    assert health["emergency_destination_label"] is None
    assert health["emergency_destinations_configured"] == 0


def test_health_reports_live_modes_when_configured(settings):
    s = live_settings(
        settings,
        emergency_connect_mode="bridge",
        emergency_destination_numbers="+2348000000112",
        emergency_destination_label="Lagos Safety Desk",
        call_routing_mode="transfer",
    )
    application = create_app(s, telephony_client=FakeTelephony())
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    with TestClient(application) as client:
        health = client.get("/api/health").json()
    assert health["emergency_connect_mode"] == "bridge"
    assert health["emergency_mode"] == "bridge"
    assert health["emergency_destination_label"] == "Lagos Safety Desk"
    assert health["emergency_destinations_configured"] == 1
    assert health["call_routing_mode"] == "transfer"
