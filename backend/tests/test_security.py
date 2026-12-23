"""Security tests: password hashing, JWT, Twilio signatures, RBAC."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.security import (
    AuthError,
    create_access_token,
    decode_access_token,
    decode_token_from_header,
    hash_password,
    verify_password,
)
from app.seed import seed_demo
from app.voice.signatures import compute_signature, validate_websocket_signature

from helpers import drive_roadside_to_offer, login_headers, provider_login, state_of


# ---------------------------------------------------------------------------
# Passwords & JWT
# ---------------------------------------------------------------------------
def test_password_hashing_roundtrip():
    hashed = hash_password("correct horse battery staple")
    assert hashed.startswith("scrypt$")
    assert "correct horse" not in hashed
    assert verify_password("correct horse battery staple", hashed) is True
    assert verify_password("wrong password", hashed) is False
    assert verify_password("", hashed) is False
    # Same password hashes differently each time (random salt).
    assert hash_password("same") != hash_password("same")
    assert verify_password("anything", "not-a-valid-hash") is False
    with pytest.raises(ValueError):
        hash_password("")


def test_jwt_roundtrip_and_expiry():
    secret = "unit-test-secret-value-1234567890"
    token = create_access_token(subject="user-1", role="provider", provider_id="prov-1", secret=secret, expires_minutes=5)
    payload = decode_access_token(token, secret=secret)
    assert payload["sub"] == "user-1"
    assert payload["role"] == "provider"
    assert payload["provider_id"] == "prov-1"

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    decoded = decode_token_from_header(creds, secret, "HS256")
    assert decoded["sub"] == "user-1"

    with pytest.raises(AuthError):
        decode_token_from_header(None, secret, "HS256")
    with pytest.raises(AuthError):
        decode_token_from_header(HTTPAuthorizationCredentials(scheme="Bearer", credentials="garbage"), secret, "HS256")
    with pytest.raises(AuthError):
        decode_token_from_header(creds, "different-secret", "HS256")

    expired = jwt.encode(
        {"sub": "user-1", "role": "admin", "exp": int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp())},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(AuthError) as excinfo:
        decode_token_from_header(HTTPAuthorizationCredentials(scheme="Bearer", credentials=expired), secret, "HS256")
    assert "expired" in excinfo.value.detail.lower()


# ---------------------------------------------------------------------------
# Twilio webhook and WebSocket signatures
# ---------------------------------------------------------------------------
def _signed_settings(settings):
    return settings.model_copy(
        update={
            "twilio_auth_token": "twilio-test-auth-token",
            "twilio_validate_signatures": True,
            "public_base_url": "https://onecall.example.com",
        }
    )


def test_twilio_webhook_signature_validation(settings):
    signed = _signed_settings(settings)
    application = create_app(signed, llm_client=None, sender=None)
    with TestClient(application) as client:
        params = {"From": "+2348005550100", "To": "+15550001111", "CallSid": "CA123"}
        url = "https://onecall.example.com/twiml"
        good_signature = compute_signature(signed.twilio_auth_token, url, params)

        # Missing signature -> rejected.
        assert client.post("/twiml", data=params).status_code == 403
        # Invalid signature -> rejected.
        assert client.post("/twiml", data=params, headers={"X-Twilio-Signature": "bad"}).status_code == 403
        # Tampered params with signature for the original params -> rejected.
        tampered = dict(params, From="+2348005559999")
        assert (
            client.post("/twiml", data=tampered, headers={"X-Twilio-Signature": good_signature}).status_code == 403
        )
        # Valid signature -> TwiML with Conversation Relay.
        response = client.post("/twiml", data=params, headers={"X-Twilio-Signature": good_signature})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/xml")
        body = response.text
        assert "<ConversationRelay" in body
        assert 'url="wss://onecall.example.com/ws/relay"' in body
        assert 'action="https://onecall.example.com/twiml/connect-action"' in body

        # connect-action also validates signatures.
        action_params = {"CallSid": "CA123", "SessionStatus": "completed"}
        action_url = "https://onecall.example.com/twiml/connect-action"
        action_sig = compute_signature(signed.twilio_auth_token, action_url, action_params)
        assert client.post("/twiml/connect-action", data=action_params).status_code == 403
        ok = client.post("/twiml/connect-action", data=action_params, headers={"X-Twilio-Signature": action_sig})
        assert ok.status_code == 200
        assert "<Hangup" in ok.text or "<Hangup/>" in ok.text


def test_websocket_signature_validation(settings):
    signed = _signed_settings(settings)
    application = create_app(signed)
    with application.state.ctx.session() as db:
        seed_demo(db, signed)
    ws_url = "wss://onecall.example.com/ws/relay"
    good_signature = compute_signature(signed.twilio_auth_token, ws_url, {})
    assert validate_websocket_signature(auth_token=signed.twilio_auth_token, url=ws_url, signature=good_signature)
    assert not validate_websocket_signature(auth_token=signed.twilio_auth_token, url=ws_url, signature="nope")
    assert not validate_websocket_signature(auth_token="", url=ws_url, signature=good_signature)

    setup = {
        "type": "setup",
        "sessionId": "VX-sig",
        "accountSid": "AC-test",
        "callSid": "CA-sig-test",
        "from": "+234-800-555-0601",
        "to": "+15550001111",
        "direction": "inbound",
        "callStatus": "ringing",
        "customParameters": {},
    }
    with TestClient(application) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/relay"):
                pass
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/relay", headers={"X-Twilio-Signature": "invalid"}):
                pass
        with client.websocket_connect("/ws/relay", headers={"X-Twilio-Signature": good_signature}) as ws:
            ws.send_json(setup)
            ws.send_json({"type": "prompt", "voicePrompt": "Hello", "last": True})
            message = ws.receive_json()
            assert message["type"] == "text"
            assert "onecall" in message["token"].lower()


def test_signature_validation_skipped_without_auth_token(settings):
    app_settings = settings.model_copy(update={"twilio_auth_token": "", "twilio_validate_signatures": True})
    application = create_app(app_settings)
    with TestClient(application) as client:
        response = client.post("/twiml", data={"From": "+2348005550100", "To": "+1555"})
        assert response.status_code == 200
        assert "<ConversationRelay" in response.text


# ---------------------------------------------------------------------------
# RBAC and IDOR on the API
# ---------------------------------------------------------------------------
def test_rbac_between_provider_and_operations(client):
    # Anonymous
    assert client.get("/api/ops/overview").status_code == 401
    assert client.get("/api/provider/profile").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/ops/overview", headers={"Authorization": "Bearer invalid"}).status_code == 401

    provider = provider_login(client, "lekki.motorcare")
    ops = login_headers(client, "ops@onecall.demo")
    admin = login_headers(client, "admin@onecall.demo")

    # Providers cannot access ops endpoints; ops cannot access provider endpoints.
    assert client.get("/api/ops/overview", headers=provider).status_code == 403
    assert client.get("/api/ops/audit", headers=provider).status_code == 403
    assert client.get("/api/provider/profile", headers=ops).status_code == 403
    assert client.get("/api/provider/offers", headers=admin).status_code == 403
    assert client.get("/api/ops/overview", headers=ops).status_code == 200
    assert client.get("/api/ops/overview", headers=admin).status_code == 200

    me = client.get("/api/auth/me", headers=provider).json()
    assert me["role"] == "provider" and me["provider_id"]


def test_login_failures_are_rejected_and_audited(client, ctx):
    response = client.post("/api/auth/login", json={"email": "ops@onecall.demo", "password": "wrong"})
    assert response.status_code == 401
    assert "access_token" not in response.json()
    from app.models import AuditEvent
    from sqlalchemy import select

    with ctx.session() as db:
        failed = db.execute(select(AuditEvent).where(AuditEvent.action == "login_failed")).scalars().all()
        assert len(failed) >= 1


def test_provider_cannot_accept_or_decline_another_providers_offer(client, ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0602")
    assert booking is not None
    offer_id = state_of(ctx, ids)["offer_id"]

    other = provider_login(client, "ajah.mechanics")
    response = client.post(f"/api/provider/offers/{offer_id}/accept", headers=other, json={"eta_minutes": 20})
    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"
    response = client.post(f"/api/provider/offers/{offer_id}/decline", headers=other, json={"reason": "nope"})
    assert response.status_code == 403

    # Offers listed for another provider never include this offer.
    offers = client.get("/api/provider/offers", headers=other).json()["offers"]
    assert all(o["id"] != offer_id for o in offers)

    # The right provider can accept.
    owner = provider_login(client, "lekki.motorcare")
    ok = client.post(f"/api/provider/offers/{offer_id}/accept", headers=owner, json={"eta_minutes": 20})
    assert ok.status_code == 200
    assert ok.json()["status"] == "PROVIDER_ACCEPTED"


def test_health_and_catalog_endpoints(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["emergency_mode"] == "simulated"
    assert health["llm_mode"] == "scripted"
    assert health["database"] == "ok"
    catalog = client.get("/api/caller/catalog").json()
    counts = {s["service_type"]: s["available_providers"] for s in catalog["services"]}
    assert counts == {"mechanic": 5, "towing": 2, "electrician": 4, "plumber": 3, "technician": 2}
    assert "demonstration data" in catalog["demo_notice"].lower()
