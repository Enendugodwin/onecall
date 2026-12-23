"""REST API tests: provider portal, operations dashboard, caller tracking, ops."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.enums import BookingStatus
from app.main import create_app
from app.models import Booking, DispatchEvent, Provider, User
from app.seed import seed_demo

from helpers import (
    drive_roadside_to_offer,
    login_headers,
    provider_login,
    say,
    start_call,
    state_of,
)


def test_provider_availability_toggle_changes_discovery(client, ctx):
    headers = provider_login(client, "lekki.motorcare")
    profile = client.get("/api/provider/profile", headers=headers).json()
    assert profile["business_name"] == "Lekki Motorcare (Demo)"
    assert profile["availability"] is True
    assert profile["verification_label"] == "DEMO VERIFIED"
    assert profile["services"][0]["base_price_minor"] == 1_500_000

    response = client.patch("/api/provider/availability", headers=headers, json={"available": False})
    assert response.status_code == 200 and response.json()["available"] is False
    catalog = client.get("/api/caller/catalog").json()
    counts = {s["service_type"]: s["available_providers"] for s in catalog["services"]}
    assert counts["mechanic"] == 4

    response = client.patch("/api/provider/availability", headers=headers, json={"available": True})
    assert response.status_code == 200 and response.json()["available"] is True
    catalog = client.get("/api/caller/catalog").json()
    counts = {s["service_type"]: s["available_providers"] for s in catalog["services"]}
    assert counts["mechanic"] == 5


def test_provider_portal_offer_accept_and_job_lifecycle(client, ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0801")
    assert booking is not None
    offer_id = state_of(ctx, ids)["offer_id"]

    headers = provider_login(client, "lekki.motorcare")
    offers = client.get("/api/provider/offers", headers=headers).json()["offers"]
    assert len(offers) == 1
    offer = offers[0]
    assert offer["id"] == offer_id
    assert offer["status"] == "sent"
    assert offer["booking"]["reference"] == booking.reference
    assert offer["booking"]["service_type"] == "mechanic"
    assert "Lekki-Epe Expressway" in offer["booking"]["location_text"]
    assert offer["amount_display"] == "₦15,000"

    accepted = client.post(
        f"/api/provider/offers/{offer_id}/accept", headers=headers, json={"eta_minutes": 20, "note": "On my way"}
    )
    assert accepted.status_code == 200
    data = accepted.json()
    assert data["status"] == "PROVIDER_ACCEPTED"
    assert data["eta_minutes"] == 20
    assert data["provider"]["business_name"] == "Lekki Motorcare (Demo)"

    # Offer disappears from the active list but remains in history.
    assert client.get("/api/provider/offers", headers=headers).json()["offers"] == []
    history = client.get("/api/provider/offers?include_history=true", headers=headers).json()["offers"]
    assert any(o["id"] == offer_id and o["status"] == "accepted" for o in history)

    jobs = client.get("/api/provider/jobs", headers=headers).json()["jobs"]
    job = next(j for j in jobs if j["id"] == booking.id)
    assert job["status"] == "PROVIDER_ACCEPTED"
    assert job["offer"]["status"] == "accepted"

    # Invalid jump straight to COMPLETED is rejected by the state machine.
    invalid = client.post(
        f"/api/provider/jobs/{booking.id}/status", headers=headers, json={"status": "COMPLETED"}
    )
    assert invalid.status_code == 409
    assert invalid.json()["code"] == "invalid_transition"

    # Invalid status string is rejected by validation.
    bad = client.post(
        f"/api/provider/jobs/{booking.id}/status", headers=headers, json={"status": "CANCELLED"}
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_status"

    for status in ("PROVIDER_EN_ROUTE", "PROVIDER_ARRIVED", "IN_PROGRESS", "COMPLETED"):
        ok = client.post(f"/api/provider/jobs/{booking.id}/status", headers=headers, json={"status": status})
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == status
    assert ok.json()["completed_at"] is not None

    # Another provider can neither see the job nor update it.
    other = provider_login(client, "ajah.mechanics")
    assert client.get("/api/provider/jobs", headers=other).json()["jobs"] == []
    forbidden = client.post(
        f"/api/provider/jobs/{booking.id}/status", headers=other, json={"status": "PROVIDER_EN_ROUTE"}
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "forbidden"


def test_provider_decline_via_api_triggers_fallback(client, ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0802")
    offer_id = state_of(ctx, ids)["offer_id"]
    headers = provider_login(client, "lekki.motorcare")
    response = client.post(f"/api/provider/offers/{offer_id}/decline", headers=headers, json={"reason": "No capacity"})
    assert response.status_code == 200
    body = response.json()
    assert body["offer"]["status"] == "declined"
    assert body["booking_status"] == "OFFERED_TO_PROVIDER"
    assert body["next_offer_id"] is not None

    # The second provider now sees the offer.
    second = provider_login(client, "ajah.mechanics")
    offers = client.get("/api/provider/offers", headers=second).json()["offers"]
    assert [o["id"] for o in offers] == [body["next_offer_id"]]

    # Declining an already-declined offer is a conflict.
    again = client.post(f"/api/provider/offers/{offer_id}/decline", headers=headers, json={"reason": "again"})
    assert again.status_code == 409
    assert again.json()["code"] == "offer_not_open"

    # Caller tracking shows the offer moved on, still not accepted.
    tracking = client.get(f"/api/caller/bookings/{booking.id}").json()
    assert tracking["status"] == "OFFERED_TO_PROVIDER"
    assert tracking["offer"]["sequence"] == 2
    assert tracking["provider"]["business_name"] == "Ajah Express Mechanics (Demo)"


def test_operations_dashboard_endpoints(client, ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0803")
    ops = login_headers(client, "ops@onecall.demo")

    overview = client.get("/api/ops/overview", headers=ops).json()
    assert overview["active_bookings"] >= 1
    assert overview["pending_offers"] >= 1
    assert overview["accepted_requests"] >= 0
    assert overview["completed_requests"] >= 0
    assert overview["providers_total"] == 19
    assert overview["providers_online"] == 16  # 19 demo providers; unavailable + 2 non-verified

    bookings = client.get("/api/ops/bookings?active_only=true", headers=ops).json()["bookings"]
    mine = next(b for b in bookings if b["id"] == booking.id)
    assert mine["status"] == "OFFERED_TO_PROVIDER"
    assert mine["provider"]["business_name"] == "Lekki Motorcare (Demo)"
    assert mine["caller"]["phone_masked"].endswith("0803")

    detail = client.get(f"/api/ops/bookings/{booking.id}", headers=ops).json()
    event_types = [e["event_type"] for e in detail["events"]]
    assert "offer_sent" in event_types
    assert "caller_approved" in event_types

    events = client.get("/api/ops/events", headers=ops).json()["events"]
    assert any(e["booking_id"] == booking.id for e in events)

    calls = client.get("/api/ops/calls", headers=ops).json()["calls"]
    call_entry = next(c for c in calls if c["id"] == ids["call_id"])
    assert call_entry["summary"]["booking_id"] == booking.id
    assert call_entry["from_masked"].endswith("0803")

    providers = client.get("/api/ops/providers", headers=ops).json()["providers"]
    assert len(providers) == 19
    assert any(p["verification_label"] == "DEMO - PENDING VERIFICATION" for p in providers)

    cancelled = client.post(
        f"/api/ops/bookings/{booking.id}/cancel", headers=ops, json={"reason": "caller called back"}
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    audit = client.get("/api/ops/audit", headers=ops).json()["events"]
    actions = {e["action"] for e in audit}
    assert "login_succeeded" in actions
    assert "booking_cancelled_by_operator" in actions


def test_operations_incident_management(client, ctx):
    ids = start_call(ctx, phone="+234-800-555-0804")
    say(ctx, ids, "My father is having difficulty breathing.")
    incident_id = state_of(ctx, ids)["emergency_incident_id"]

    ops = login_headers(client, "ops@onecall.demo")
    incidents = client.get("/api/ops/incidents", headers=ops).json()["incidents"]
    incident = next(i for i in incidents if i["id"] == incident_id)
    assert incident["simulated"] is True
    assert incident["simulation_label"] == "SIMULATED ESCALATION"
    assert incident["status"] == "open"
    assert incident["kind"] == "medical"
    assert "112" in " ".join(incident["guidance"])

    ack = client.post(f"/api/ops/incidents/{incident_id}/acknowledge", headers=ops)
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"
    assert ack.json()["acknowledged_by"] == "ops@onecall.demo"

    closed = client.post(f"/api/ops/incidents/{incident_id}/close", headers=ops, json={"note": "caller advised"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_at"] is not None

    # Closing again is idempotent.
    again = client.post(f"/api/ops/incidents/{incident_id}/close", headers=ops, json={})
    assert again.status_code == 200

    # Providers cannot touch incidents.
    provider = provider_login(client, "lekki.motorcare")
    assert client.get("/api/ops/incidents", headers=provider).status_code == 403
    assert client.post(f"/api/ops/incidents/{incident_id}/acknowledge", headers=provider).status_code == 403


def test_operations_provider_verification_update(client, ctx):
    ops = login_headers(client, "ops@onecall.demo")
    with ctx.session() as db:
        provider_id = db.execute(select(Provider).where(Provider.business_name == "Lekki Motorcare (Demo)")).scalar_one().id

    suspended = client.post(
        f"/api/ops/providers/{provider_id}/verification", headers=ops, json={"status": "suspended"}
    )
    assert suspended.status_code == 200
    assert suspended.json()["verification_status"] == "suspended"
    catalog = client.get("/api/caller/catalog").json()
    assert {s["service_type"]: s["available_providers"] for s in catalog["services"]}["mechanic"] == 4

    restored = client.post(
        f"/api/ops/providers/{provider_id}/verification", headers=ops, json={"status": "verified"}
    )
    assert restored.status_code == 200
    catalog = client.get("/api/caller/catalog").json()
    assert {s["service_type"]: s["available_providers"] for s in catalog["services"]}["mechanic"] == 5

    invalid = client.post(
        f"/api/ops/providers/{provider_id}/verification", headers=ops, json={"status": "super-verified"}
    )
    assert invalid.status_code == 422
    missing = client.post("/api/ops/providers/nope/verification", headers=ops, json={"status": "verified"})
    assert missing.status_code == 404


def test_caller_tracking_cancel_and_errors(client, ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0805")
    assert booking is not None

    tracking = client.get(f"/api/caller/bookings/{booking.id}")
    assert tracking.status_code == 200
    data = tracking.json()
    assert data["status"] == "OFFERED_TO_PROVIDER"
    assert data["can_cancel"] is True
    assert data["provider"]["business_name"] == "Lekki Motorcare (Demo)"
    assert data["provider"]["contact_phone"] is None
    assert data["caller"]["id"] is None
    assert data["caller"]["phone_masked"].endswith("0805")
    assert data["events"]
    assert data["id"] == booking.id

    cancelled = client.post(f"/api/caller/bookings/{booking.id}/cancel", json={"reason": "found my own mechanic"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["can_cancel"] is False

    again = client.post(f"/api/caller/bookings/{booking.id}/cancel", json={})
    assert again.status_code == 409
    assert again.json()["code"] == "booking_closed"

    missing = client.get("/api/caller/bookings/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404
    assert missing.json()["code"] == "booking_not_found"

    with ctx.session() as db:
        offer = db.query(DispatchEvent).filter(DispatchEvent.event_type == "booking_cancelled").first()
        assert offer is not None


def test_security_headers_and_unknown_booking_for_ops(client):
    health = client.get("/api/health")
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "no-referrer"
    ops = login_headers(client, "ops@onecall.demo")
    missing = client.get("/api/ops/bookings/does-not-exist", headers=ops)
    assert missing.status_code == 404
    assert missing.json()["code"] == "booking_not_found"
    missing_offer = client.post(
        "/api/provider/offers/does-not-exist/accept",
        headers=provider_login(client, "lekki.motorcare"),
        json={},
    )
    assert missing_offer.status_code == 404


def test_login_rate_limiting(settings):
    limited = settings.model_copy(
        update={"rate_limit_enabled": True, "login_rate_limit_per_minute": 3, "rate_limit_per_minute": 100}
    )
    application = create_app(limited)
    with application.state.ctx.session() as db:
        seed_demo(db, limited)
    with TestClient(application) as client:
        for _ in range(3):
            response = client.post("/api/auth/login", json={"email": "ops@onecall.demo", "password": "wrong"})
            assert response.status_code == 401
        blocked = client.post("/api/auth/login", json={"email": "ops@onecall.demo", "password": "wrong"})
        assert blocked.status_code == 429
        assert blocked.headers.get("Retry-After") == "60"
        # Other endpoints keep working.
        assert client.get("/api/health").status_code == 200
