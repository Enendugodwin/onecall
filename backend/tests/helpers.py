"""Test helpers for driving ONECALL conversations and API sessions."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

from app.models import Call, Caller, Conversation, Provider, ProviderOffer, Booking

TEST_PASSWORD = "Test-Demo-Pass-1!"

LIVE_TWILIO = {
    "twilio_account_sid": "AC-live-test",
    "twilio_auth_token": "twilio-live-test-token",
    "twilio_phone_number": "+15550001111",
    # Webhook signature checks are disabled in relay tests that are not about
    # signatures; dedicated tests enable them explicitly.
    "twilio_validate_signatures": False,
}


class FakeTelephony:
    """In-memory stand-in for ``TwilioTelephonyClient``."""

    def __init__(self) -> None:
        self.created: list[dict] = []
        self.updated: list[dict] = []
        self.fail_create: str | None = None

    def create_call(self, *, to, from_, url, status_callback, status_callback_events, timeout=25) -> str:
        if self.fail_create:
            raise RuntimeError(self.fail_create)
        sid = f"CA-outbound-{len(self.created) + 1}"
        self.created.append(
            {
                "to": to,
                "from_": from_,
                "url": url,
                "status_callback": status_callback,
                "status_callback_events": list(status_callback_events),
                "timeout": timeout,
                "sid": sid,
            }
        )
        return sid

    def update_call(self, call_sid: str, *, twiml=None, status=None) -> None:
        self.updated.append({"call_sid": call_sid, "twiml": twiml, "status": status})


def live_settings(settings, **overrides):
    """Copy the test settings with fake Twilio credentials (live connections enabled)."""
    base = dict(LIVE_TWILIO)
    base.update(overrides)
    return settings.model_copy(update=base)


def start_call(ctx, phone: str = "+234-800-555-0100", call_sid: str | None = None) -> dict:
    call_sid = call_sid or f"CA-{uuid4().hex[:12]}"
    with ctx.session() as db:
        caller = db.execute(select(Caller).where(Caller.phone == phone)).scalars().first()
        if caller is None:
            caller = Caller(phone=phone)
            db.add(caller)
            db.flush()
        call = Call(
            twilio_call_sid=call_sid,
            from_number=phone,
            to_number="+15550001111",
            status="in_progress",
        )
        db.add(call)
        db.flush()
        conversation = Conversation(call_id=call.id, state={"caller_id": caller.id})
        db.add(conversation)
        db.flush()
        call.conversation_id = conversation.id
        return {
            "conversation_id": conversation.id,
            "call_id": call.id,
            "caller_id": caller.id,
            "call_sid": call_sid,
        }


def say(ctx, ids: dict, text: str) -> str:
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        return ctx.orchestrator.handle_turn(
            db, conversation=conversation, call=call, caller=caller, text=text
        )


def state_of(ctx, ids: dict) -> dict:
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        return dict(conversation.state or {})


def booking_of(ctx, booking_id: str) -> Booking | None:
    with ctx.session() as db:
        return db.get(Booking, booking_id)


def offer_of(ctx, offer_id: str) -> ProviderOffer | None:
    with ctx.session() as db:
        return db.get(ProviderOffer, offer_id)


def provider_by_name(ctx, business_name: str) -> Provider:
    with ctx.session() as db:
        provider = db.execute(select(Provider).where(Provider.business_name == business_name)).scalar_one()
        db.expunge(provider)
        return provider


def provider_login(client, login: str) -> dict:
    return login_headers(client, f"{login}@onecall.demo")


def login_headers(client, email: str, password: str = TEST_PASSWORD) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def drive_roadside_to_offer(ctx, phone: str = "+234-800-555-0199") -> tuple[dict, Booking | None]:
    """Run the scripted roadside flow up to an offer being sent (not accepted)."""
    ids = start_call(ctx, phone=phone)
    reply = say(ctx, ids, "My car just broke down around Lekki-Epe Expressway. I need someone to come and help.")
    assert "safe" in reply.lower()
    reply = say(ctx, ids, "Yes, I'm safe.")
    assert "lekkimotorcare" in reply.lower().replace(" ", "")
    reply = say(ctx, ids, "Yes, please.")
    state = state_of(ctx, ids)
    booking = None
    if state.get("booking_id"):
        with ctx.session() as db:
            booking = db.get(Booking, state["booking_id"])
    return ids, booking
