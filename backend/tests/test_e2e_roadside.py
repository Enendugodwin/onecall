"""End-to-end roadside booking test.

Drives a complete roadside-assistance booking through the real interfaces:
Conversation Relay WebSocket (simulating Twilio) -> provider acceptance via the
portal REST API -> caller tracking -> provider job lifecycle -> notification.
"""

from __future__ import annotations

import time
from uuid import uuid4

from sqlalchemy import select

from app.models import Booking, Call, Conversation, Notification, Provider, ProviderOffer

from helpers import login_headers, provider_login


def setup_payload(call_sid: str, phone: str) -> dict:
    return {
        "type": "setup",
        "sessionId": f"VX-{call_sid}",
        "accountSid": "AC-e2e",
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


def conversation_state(ctx, call_sid: str) -> dict:
    with ctx.session() as db:
        call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalar_one()
        conversation = db.get(Conversation, call.conversation_id)
        return dict(conversation.state or {})


def test_complete_roadside_booking_end_to_end(client, ctx):
    call_sid = f"CA-e2e-{uuid4().hex[:10]}"
    caller_phone = "+234-800-555-0901"

    with client.websocket_connect("/ws/relay") as ws:
        ws.send_json(setup_payload(call_sid, caller_phone))

        # --- 1. Caller explains the problem; safety is checked first -------
        reply = ws_say(ws, "My car just broke down around Lekki-Epe Expressway. I need someone to come and help.")
        assert "somewhere safe" in reply.lower()

        # --- 2. Caller confirms safety; ONECALL presents a demo provider ----
        reply = ws_say(ws, "Yes, I'm safe.")
        lowered = reply.lower()
        assert "lekki motorcare (demo)" in lowered
        assert "15,000 naira" in lowered
        assert "25 minutes" in lowered
        assert "if they accept" in lowered
        assert "demo providers" in lowered

        # --- 3. Caller approves; offer is sent but NOT yet accepted ---------
        reply = ws_say(ws, "Yes, please.")
        lowered = reply.lower()
        assert "sent to lekki motorcare (demo)" in lowered
        assert "haven't accepted yet" in lowered
        assert "accepted your request" not in lowered

        state = conversation_state(ctx, call_sid)
        booking_id = state["booking_id"]
        offer_id = state["offer_id"]
        reference = state["booking_reference"]
        assert reference.startswith("OC-")

        # --- 4. Before the provider responds, the agent stays honest --------
        reply = ws_say(ws, "Did they accept?")
        assert "haven't confirmed" in reply.lower()
        assert "accepted" not in reply.lower()

        with ctx.session() as db:
            booking = db.get(Booking, booking_id)
            assert booking.status == "OFFERED_TO_PROVIDER"
            assert booking.reference == reference
            offer = db.get(ProviderOffer, offer_id)
            assert offer.status == "sent"
            assert offer.provider.business_name == "Lekki Motorcare (Demo)"
            provider_before = offer.provider.completed_jobs

        # --- 5. Provider sees the offer in the portal and accepts -----------
        provider_headers = provider_login(client, "lekki.motorcare")
        offers = client.get("/api/provider/offers", headers=provider_headers).json()["offers"]
        portal_offer = next(o for o in offers if o["id"] == offer_id)
        assert portal_offer["booking"]["reference"] == reference
        assert portal_offer["amount_display"] == "₦15,000"

        # A different provider cannot steal the job.
        intruder = provider_login(client, "ajah.mechanics")
        steal = client.post(f"/api/provider/offers/{offer_id}/accept", headers=intruder, json={"eta_minutes": 20})
        assert steal.status_code == 403

        accepted = client.post(
            f"/api/provider/offers/{offer_id}/accept",
            headers=provider_headers,
            json={"eta_minutes": 20, "note": "Mechanic assigned"},
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["status"] == "PROVIDER_ACCEPTED"
        assert accepted.json()["eta_minutes"] == 20

        # --- 6. The voice agent can now confirm truthfully -----------------
        reply = ws_say(ws, "Did they accept?")
        lowered = reply.lower()
        assert "has accepted your request" in lowered
        assert "20 minutes" in reply
        assert reference in reply
        assert "sent the confirmation" in lowered

        # --- 7. Caller tracking page data -----------------------------------
        tracking = client.get(f"/api/caller/bookings/{booking_id}")
        assert tracking.status_code == 200
        data = tracking.json()
        assert data["status"] == "PROVIDER_ACCEPTED"
        assert data["eta_minutes"] == 20
        assert data["amount_display"] == "₦15,000"
        assert data["provider"]["business_name"] == "Lekki Motorcare (Demo)"
        assert data["provider"]["id"]
        event_types = [e["event_type"] for e in data["events"]]
        for expected in (
            "service_request_created",
            "caller_approved",
            "booking_created",
            "booking_approved",
            "booking_offered",
            "offer_sent",
            "provider_accepted",
        ):
            assert expected in event_types

        # --- 8. Provider moves the job through its lifecycle ----------------
        for status in ("PROVIDER_EN_ROUTE", "PROVIDER_ARRIVED", "IN_PROGRESS", "COMPLETED"):
            updated = client.post(
                f"/api/provider/jobs/{booking_id}/status", headers=provider_headers, json={"status": status}
            )
            assert updated.status_code == 200, updated.text

        reply = ws_say(ws, "Any update?")
        assert "completed" in reply.lower()
        assert reference in reply

        # --- 9. Operations dashboard sees everything ------------------------
        ops = login_headers(client, "ops@onecall.demo")
        overview = client.get("/api/ops/overview", headers=ops).json()
        assert overview["completed_requests"] >= 1
        detail = client.get(f"/api/ops/bookings/{booking_id}", headers=ops).json()
        assert detail["status"] == "COMPLETED"
        assert detail["provider"]["business_name"] == "Lekki Motorcare (Demo)"
        event_types = [e["event_type"] for e in detail["events"]]
        assert "booking_completed" in event_types

    # --- 10. After hang-up: call closed, notifications recorded, job count --
    deadline = time.time() + 10
    call = None
    while time.time() < deadline:
        with ctx.session() as db:
            call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalar_one_or_none()
        if call is not None and call.status == "completed":
            break
        time.sleep(0.05)
    assert call is not None and call.status == "completed" and call.ended_at is not None

    with ctx.session() as db:
        notifications = db.execute(select(Notification).where(Notification.booking_id == booking_id)).scalars().all()
        body = " ".join(n.body for n in notifications)
        assert reference in body
        assert "confirmed" in body.lower()
        assert "is complete" in body.lower()
        assert all(n.status in ("simulated", "sent", "failed") for n in notifications)
        provider = db.execute(select(Provider).where(Provider.business_name == "Lekki Motorcare (Demo)")).scalar_one()
        assert provider.completed_jobs == provider_before + 1
