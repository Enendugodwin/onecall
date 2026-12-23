"""Tests for Demo Mode: guided scenarios, interactive simulator, and safety."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.enums import NotificationStatus
from app.main import create_app
from app.models import (
    Booking,
    Call,
    Caller,
    CallRoute,
    Conversation,
    EmergencyIncident,
    Notification,
    ProviderOffer,
)
from app.seed import seed_demo

from helpers import FakeTelephony, live_settings, login_headers


class RecordingSender:
    """A real-looking sender that must never be used by Demo Mode."""

    mode = "test"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, body: str):
        self.sent.append((to, body))
        return NotificationStatus.SENT, "SM-real-1", None


def test_demo_routes_disabled_when_demo_mode_is_false(settings):
    s = settings.model_copy(update={"demo_mode": False})
    application = create_app(s, sender=RecordingSender())
    with TestClient(application) as client:
        assert client.get("/api/health").json()["demo_mode"] is False
        assert client.get("/api/demo/scenarios").status_code == 404
        assert client.post("/api/demo/sessions").status_code == 404
        assert client.post("/api/demo/scenarios/roadside_rescue/run").status_code == 404


def test_scenario_catalogue(client):
    response = client.get("/api/demo/scenarios")
    assert response.status_code == 200
    data = response.json()
    assert data["demo_mode"] is True
    ids = [item["id"] for item in data["scenarios"]]
    assert ids == [
        "roadside_rescue",
        "home_electrician",
        "provider_fallback",
        "location_correction",
        "emergency_simulated",
        "multi_intent",
        "bank_routing",
        "recipe_sms",
        "passport_renewal",
        "drivers_licence",
        "provider_directions",
        "sms_address_while_on_call",
    ]
    assert all(item["title"] and item["blurb"] and item["tag"] for item in data["scenarios"])
    assert "no real phone call is placed" in data["notice"].lower()
    assert "ONECALL" in data["greeting"]
    assert client.get("/api/health").json()["demo_mode"] is True


def test_roadside_rescue_scenario_runs_against_real_backend(client, ctx):
    response = client.post("/api/demo/scenarios/roadside_rescue/run")
    assert response.status_code == 200
    data = response.json()
    transcript = data["transcript"]
    roles = [entry["role"] for entry in transcript]
    assert roles[0] == "system" and roles[1] == "oncall"
    assert "caller" in roles and "provider" in roles
    joined = " ".join(entry["text"] for entry in transcript)
    assert "somewhere safe" in joined.lower()
    assert "15,000 naira" in joined
    assert "haven't accepted yet" in joined
    assert "Demo provider action" in joined
    assert "Lekki Motorcare (Demo) accepted the job" in joined
    assert "has accepted your request" in joined
    assert "simulated" not in joined.lower()  # a normal booking, not an emergency

    summary = data["summary"]
    booking = summary["booking"]
    assert booking["status"] == "PROVIDER_ACCEPTED"
    assert booking["eta_minutes"] == 20
    assert booking["provider"]["business_name"] == "Lekki Motorcare (Demo)"
    assert summary["pending_offer"] is None
    assert summary["notifications"]
    assert all(n["status"] == "simulated" for n in summary["notifications"])
    assert any(booking["reference"] in n["body"] for n in summary["notifications"])

    with ctx.session() as db:
        call = db.execute(select(Call).where(Call.twilio_call_sid.like("CA-demo-%"))).scalars().first()
        assert call is not None
        assert call.direction == "demo" and call.to_number == "demo-mode"
        assert call.status == "completed" and call.ended_at is not None
        conversation = db.get(Conversation, data["session_id"])
        assert conversation.state["demo_mode"] is True
        assert conversation.state["demo_scenario"] == "roadside_rescue"
        caller = db.get(Caller, conversation.state["caller_id"])
        assert caller.phone.startswith("+155501") and len(caller.phone) == 9
        stored = db.get(Booking, booking["id"])
        assert stored.status == "PROVIDER_ACCEPTED"

    # The same booking and call are visible to operations (real backend data).
    ops = login_headers(client, "ops@onecall.demo")
    calls = client.get("/api/ops/calls", headers=ops).json()["calls"]
    assert any(c["summary"].get("demo") is True for c in calls)
    bookings = client.get("/api/ops/bookings", headers=ops).json()["bookings"]
    assert any(b["id"] == booking["id"] for b in bookings)


def test_home_electrician_scenario(client):
    data = client.post("/api/demo/scenarios/home_electrician/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "Yaba Volt Electric (Demo)" in joined
    assert "8,500 naira" in joined
    assert "has accepted your request" in joined.lower()
    booking = data["summary"]["booking"]
    assert booking["status"] == "PROVIDER_ACCEPTED"
    assert booking["provider"]["business_name"] == "Yaba Volt Electric (Demo)"
    assert booking["eta_minutes"] == 20


def test_emergency_scenario_is_simulated_with_location(client):
    data = client.post("/api/demo/scenarios/emergency_simulated/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"]).lower()
    assert "112" in joined
    assert "simulated" in joined
    assert "has not contacted any emergency service" in joined
    incident = data["summary"]["incident"]
    assert incident["kind"] == "medical"
    assert incident["simulated"] is True
    assert incident["location_text"] == "Yaba, Lagos"
    assert incident["status"] == "open"
    assert data["summary"]["booking"] is None


def test_multi_intent_scenario(client):
    data = client.post("/api/demo/scenarios/multi_intent/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"]).lower()
    assert "yaba volt electric (demo)" in joined
    assert "demo health clinic" in joined


def test_provider_fallback_scenario(client):
    data = client.post("/api/demo/scenarios/provider_fallback/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "Lekki Motorcare (Demo) declined" in joined
    assert "Ajah Express Mechanics (Demo)" in joined
    assert "didn't take the request" in joined.lower()
    assert "haven't confirmed" in joined.lower()
    booking = data["summary"]["booking"]
    assert booking["status"] == "PROVIDER_ACCEPTED"
    assert booking["provider"]["business_name"] == "Ajah Express Mechanics (Demo)"
    assert [(offer["sequence"], offer["status"]) for offer in booking["offers"]] == [
        (1, "declined"),
        (2, "accepted"),
    ]


def test_location_correction_scenario(client):
    data = client.post("/api/demo/scenarios/location_correction/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"]).lower()
    assert "updated your location to yaba, lagos" in joined
    assert "surulere breakdown pros (demo)" in joined
    booking = data["summary"]["booking"]
    assert booking["provider"]["business_name"] == "Surulere Breakdown Pros (Demo)"
    assert booking["status"] == "PROVIDER_ACCEPTED"


def test_bank_routing_scenario_is_honest_in_simulated_mode(client, ctx):
    data = client.post("/api/demo/scenarios/bank_routing/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "GTBank Customer Support (Demo)" in joined
    assert "isn't enabled" in joined
    assert "+15550100117" in joined
    assert data["summary"]["route"] is None
    with ctx.session() as db:
        assert db.execute(select(CallRoute)).scalars().all() == []


def test_recipe_scenario_never_uses_the_real_sms_sender(settings):
    sender = RecordingSender()
    application = create_app(settings, sender=sender)
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    with TestClient(application) as client:
        data = client.post("/api/demo/scenarios/recipe_sms/run").json()
        joined = " ".join(entry["text"] for entry in data["transcript"])
        assert "Jollof Rice" in joined
        assert "SMS delivery isn't connected" in joined
        assert sender.sent == []  # Demo Mode uses its own simulated sender
        notification = data["summary"]["notifications"][0]
        assert notification["status"] == "simulated"
        assert "[ONECALL demo info] Jollof Rice" in notification["body"]


def test_passport_renewal_scenario_gives_guide_and_prepares_checklist(client):
    data = client.post("/api/demo/scenarios/passport_renewal/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "passport.immigration.gov.ng" in joined
    assert "Nigeria Immigration Service" in joined
    assert "official portal" in joined.lower()
    notifications = data["summary"]["notifications"]
    assert notifications
    assert notifications[0]["status"] == "simulated"
    assert "[ONECALL guide]" in notifications[0]["body"]
    assert "passport.immigration.gov.ng" in notifications[0]["body"]


def test_drivers_licence_scenario_sends_official_link(client):
    data = client.post("/api/demo/scenarios/drivers_licence/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "nigeriadriverslicence.frsc.gov.ng" in joined
    assert "Federal Road Safety Corps" in joined
    notifications = data["summary"]["notifications"]
    assert notifications and notifications[0]["status"] == "simulated"
    assert "official link" in notifications[0]["body"].lower()


def test_provider_directions_scenario_sends_maps_link(client):
    data = client.post("/api/demo/scenarios/provider_directions/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "Lekki Motorcare (Demo)" in joined
    assert "google.com/maps" in joined
    booking = data["summary"]["booking"]
    assert booking["status"] == "PROVIDER_ACCEPTED"
    directions = [n for n in data["summary"]["notifications"] if "directions" in n["body"].lower()]
    assert directions and directions[0]["status"] == "simulated"
    assert "google.com/maps/dir" in directions[0]["body"]


def test_sms_address_mid_call_scenario_uses_inbound_sms(client):
    data = client.post("/api/demo/scenarios/sms_address_while_on_call/run").json()
    joined = " ".join(entry["text"] for entry in data["transcript"])
    assert "(texts ONECALL) 24 Herbert Macaulay Way, Yaba, Lagos" in joined
    assert "got your text" in joined.lower()
    assert "Yaba, Lagos" in joined
    summary = data["summary"]
    assert summary["inbound_sms"] and summary["inbound_sms"][0]["linked_to_call"] is True
    booking = summary["booking"]
    assert booking is not None
    assert booking["status"] == "OFFERED_TO_PROVIDER"
    assert "Yaba Pipeworks Plumbing (Demo)" in booking["provider"]["business_name"]


def test_interactive_caller_text_endpoint_links_sms(client):
    session_id = client.post("/api/demo/sessions").json()["session_id"]
    r = client.post(
        f"/api/demo/sessions/{session_id}/messages", json={"text": "I need an electrician."}
    )
    assert "Which area of Lagos" in r.json()["reply"]

    text = client.post(
        f"/api/demo/sessions/{session_id}/text",
        json={"text": "12 Commercial Avenue, Yaba, Lagos"},
    )
    assert text.status_code == 200
    body = text.json()
    assert body["linked_to_call"] is True and body["call_id"] and body["conversation_id"]

    r = client.post(
        f"/api/demo/sessions/{session_id}/messages",
        json={"text": "I've texted you my address."},
    )
    reply = r.json()["reply"]
    assert "Got your text" in reply and "Yaba, Lagos" in reply
    assert "Yaba Volt Electric (Demo)" in reply
    assert r.json()["summary"]["inbound_sms"][0]["body"] == "12 Commercial Avenue, Yaba, Lagos"
    assert client.post(f"/api/demo/sessions/{session_id}/text", json={"text": "  "}).status_code == 422


def test_interactive_session_full_provider_flow(client, ctx):
    started = client.post("/api/demo/sessions")
    assert started.status_code == 200
    session_id = started.json()["session_id"]
    assert started.json()["phone_masked"].startswith("*")

    r = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "My car just broke down around Lekki-Epe Expressway."})
    assert r.status_code == 200 and "somewhere safe" in r.json()["reply"].lower()
    assert r.json()["summary"]["flow"] == "service"

    r = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "Yes, I'm safe."})
    assert "Lekki Motorcare (Demo)" in r.json()["reply"]
    assert r.json()["summary"]["pending_offer"] is None

    r = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "Yes, please."})
    pending = r.json()["summary"]["pending_offer"]
    assert pending is not None
    assert pending["provider_name"] == "Lekki Motorcare (Demo)"
    assert pending["amount_display"] == "₦15,000"

    # Provider declines → ONECALL falls back to the next provider's offer.
    declined = client.post(
        f"/api/demo/sessions/{session_id}/provider-action",
        json={"action": "decline", "reason": "Busy"},
    )
    assert declined.status_code == 200
    assert "Lekki Motorcare (Demo) declined (Busy)" in declined.json()["message"]
    assert "Ajah Express Mechanics (Demo)" in declined.json()["message"]
    assert declined.json()["summary"]["pending_offer"]["provider_name"] == "Ajah Express Mechanics (Demo)"

    r = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "Any update?"})
    assert "haven't confirmed" in r.json()["reply"].lower()

    accepted = client.post(
        f"/api/demo/sessions/{session_id}/provider-action",
        json={"action": "accept", "eta_minutes": 15},
    )
    assert accepted.status_code == 200
    assert accepted.json()["summary"]["booking"]["status"] == "PROVIDER_ACCEPTED"
    assert accepted.json()["summary"]["booking"]["eta_minutes"] == 15
    assert accepted.json()["summary"]["pending_offer"] is None

    r = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "Did they accept?"})
    assert "has accepted your request" in r.json()["reply"].lower()
    assert "15 minutes" in r.json()["reply"]

    # Nothing left to accept; ending closes the synthetic call.
    again = client.post(f"/api/demo/sessions/{session_id}/provider-action", json={"action": "accept"})
    assert again.status_code == 409 and again.json()["code"] == "demo_no_pending_offer"
    ended = client.post(f"/api/demo/sessions/{session_id}/end")
    assert ended.status_code == 200 and ended.json()["ended"] is True
    blocked = client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "Hello?"})
    assert blocked.status_code == 409 and blocked.json()["code"] == "demo_call_ended"

    with ctx.session() as db:
        conversation = db.get(Conversation, session_id)
        call = db.get(Call, conversation.call_id)
        assert call.status == "completed" and call.ended_at is not None


def test_demo_validation_errors(client):
    assert client.post("/api/demo/scenarios/does-not-exist/run").status_code == 404
    missing = str(uuid4())
    assert client.post(f"/api/demo/sessions/{missing}/messages", json={"text": "hi"}).status_code == 404
    assert client.post(f"/api/demo/sessions/{missing}/provider-action", json={"action": "accept"}).status_code == 404
    assert client.post(f"/api/demo/sessions/{missing}/end").status_code == 404
    session_id = client.post("/api/demo/sessions").json()["session_id"]
    assert client.post(f"/api/demo/sessions/{session_id}/messages", json={"text": "   "}).status_code == 422
    assert client.post(f"/api/demo/sessions/{session_id}/provider-action", json={"action": "fly"}).status_code == 422
    no_offer = client.post(f"/api/demo/sessions/{session_id}/provider-action", json={"action": "accept"})
    assert no_offer.status_code == 409 and no_offer.json()["code"] == "demo_no_pending_offer"


def test_demo_mode_suppresses_live_handoffs_and_never_dials(settings):
    telephony = FakeTelephony()
    s = live_settings(
        settings,
        demo_mode=True,
        emergency_connect_mode="transfer",
        emergency_destination_numbers="+2348000000112",
        emergency_destination_label="Lagos Safety Desk",
        call_routing_mode="transfer",
    )
    application = create_app(s, telephony_client=telephony)
    with application.state.ctx.session() as db:
        seed_demo(db, s)
    with TestClient(application) as client:
        # Emergency: the scripted agent produces the live "connecting you" reply, but
        # Demo Mode suppresses the handoff so nobody is really dialled.
        session_id = client.post("/api/demo/sessions").json()["session_id"]
        r = client.post(
            f"/api/demo/sessions/{session_id}/messages",
            json={"text": "My father is having difficulty breathing. We're in Yaba."},
        )
        data = r.json()
        assert "connecting you to lagos safety desk now" in data["reply"].lower()
        assert data["suppressed_handoff"]["kind"] == "emergency"
        assert data["suppressed_handoff"]["mode"] == "transfer"
        assert data["summary"]["suppressed_handoff"]["mode"] == "transfer"

        # Routing: same suppression for directory call routing.
        session_id2 = client.post("/api/demo/sessions").json()["session_id"]
        r2 = client.post(
            f"/api/demo/sessions/{session_id2}/messages",
            json={"text": "Transfer me to GTBank customer support."},
        )
        data2 = r2.json()
        assert "connecting you to gtbank customer support (demo) now" in data2["reply"].lower()
        assert data2["suppressed_handoff"]["kind"] == "route"
        assert telephony.created == [] and telephony.updated == []

        with application.state.ctx.session() as db:
            incident = db.execute(
                select(EmergencyIncident).where(
                    EmergencyIncident.conversation_id == session_id
                )
            ).scalar_one()
            # The incident exists for the ops dashboard, but its connect status never left "requested".
            assert incident.connect_status == "requested"
            assert incident.connect_call_sid is None
