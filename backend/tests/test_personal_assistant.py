"""Tests for the personal-assistant additions: government service guides,
SMS directions/tracking links, inbound SMS during a call, and caller memory."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.agent.tools import ToolContext, ToolError, execute_tool
from app.enums import NotificationStatus
from app.models import Call, Caller, Conversation, ConversationEvent, Notification, SmsMessage
from app.services import dispatch, government

from helpers import (
    drive_roadside_to_offer,
    login_headers,
    say,
    start_call,
    state_of,
)


class RecordingSender:
    mode = "test"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, body: str):
        self.sent.append((to, body))
        return NotificationStatus.SENT, "SM-out-1", None


# ---------------------------------------------------------------------------
# Government service guides
# ---------------------------------------------------------------------------
def test_government_guides_are_seeded_and_public(client, ctx):
    response = client.get("/api/government/services")
    assert response.status_code == 200
    data = response.json()
    slugs = {s["slug"] for s in data["services"]}
    assert {
        "drivers-licence-new",
        "drivers-licence-renewal",
        "passport-new",
        "passport-renewal",
        "nin-enrolment",
        "tin-registration",
        "business-name-cac",
    } <= slugs
    assert "not official government decisions" in data["disclaimer"].lower()
    for service in data["services"]:
        assert service["official_url"].startswith("https://")
        assert service["documents"] and service["steps"]
        assert service["fee_note"]  # points to the portal, no invented amounts
        assert "₦" not in service["fee_note"]

    detail = client.get("/api/government/services/passport-renewal")
    assert detail.status_code == 200
    passport = detail.json()["service"]
    assert passport["agency"] == "Nigeria Immigration Service (NIS)"
    assert passport["official_url"] == "https://passport.immigration.gov.ng"
    assert any("Old passport" in doc for doc in passport["documents"])

    assert client.get("/api/government/services/does-not-exist").status_code == 404


def test_scripted_government_guide_then_checklist_by_sms(ctx):
    ids = start_call(ctx)
    reply = say(ctx, ids, "I need a drivers license.")
    assert "Federal Road Safety Corps" in reply
    assert "Apply on the official FRSC driver's licence portal" in reply
    assert "text me the checklist" in reply.lower()
    assert state_of(ctx, ids)["flow"] == "government"

    reply = say(ctx, ids, "Yes, text me the checklist.")
    assert "can't send a text right now" in reply.lower()
    assert "nigeriadriverslicence.frsc.gov.ng" in reply

    with ctx.session() as db:
        notification = db.execute(
            select(Notification).order_by(Notification.created_at.desc())
        ).scalars().first()
        assert notification is not None
        assert notification.status == "simulated"
        assert notification.body.startswith("[ONECALL guide] New driver's licence")
        assert "nigeriadriverslicence.frsc.gov.ng" in notification.body
        assert "Confirm details on the official portal" in notification.body
        assert len(notification.body) <= government.MAX_CHECKLIST_SMS_LENGTH
    assert state_of(ctx, ids)["flow"] is None


def test_scripted_passport_renewal_sends_official_link_only(ctx):
    ids = start_call(ctx)
    reply = say(ctx, ids, "I need to renew my passport.")
    # "renew my passport" picks the renewal guide, not the first-passport guide.
    assert "renew or re-issue" in reply.lower()
    assert "Nigeria Immigration Service" in reply
    assert "official NIS passport portal" in reply

    reply = say(ctx, ids, "Text me the link.")
    assert "official link for Passport renewal" in reply or "official link for Passport renewal or re-issue" in reply
    assert "passport.immigration.gov.ng" in reply
    with ctx.session() as db:
        notification = db.execute(
            select(Notification).order_by(Notification.created_at.desc())
        ).scalars().first()
        assert notification.body.startswith("[ONECALL official link]")
        assert "passport.immigration.gov.ng" in notification.body
        assert "steps:" not in notification.body.lower()


def test_government_tools_with_real_sender_report_sent_and_are_bounded(ctx):
    sender = RecordingSender()
    ids = start_call(ctx)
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
            sender=sender,
        )
        search = execute_tool(tool_ctx, "search_government_services", {"query": "register a business name"})
        assert search["count"] >= 1
        assert search["matches"][0]["slug"] == "business-name-cac"
        assert "not official government decisions" in search["disclaimer"].lower()
        assert "never invent" in search["note"].lower()

        guide = execute_tool(tool_ctx, "get_government_service", {"service_id": search["matches"][0]["id"]})
        assert guide["agency"] == "Corporate Affairs Commission (CAC)"
        assert guide["official_url"] == "https://www.cac.gov.ng"

        sent = execute_tool(tool_ctx, "send_government_checklist_sms", {})
        assert sent["delivery"] == "sent"
        assert sender.sent and sender.sent[0][0] == caller.phone
        assert "[ONECALL guide]" in sender.sent[0][1]
        assert len(sender.sent[0][1]) <= government.MAX_CHECKLIST_SMS_LENGTH

        link = execute_tool(tool_ctx, "send_official_link_sms", {})
        assert link["delivery"] == "sent"
        assert "https://www.cac.gov.ng" in sender.sent[1][1]

        no_match = execute_tool(tool_ctx, "search_government_services", {"query": "zzzz"})
        assert no_match["count"] == 0
        with pytest.raises(ToolError) as excinfo:
            execute_tool(tool_ctx, "get_government_service", {"service_id": "does-not-exist"})
        assert excinfo.value.code == "service_not_found"


def test_scripted_unknown_government_service_does_not_invent_anything(ctx):
    ids = start_call(ctx)
    reply = say(ctx, ids, "I need a firearms licence.")
    assert "can help with" in reply.lower()
    with ctx.session() as db:
        assert db.execute(select(Notification)).scalars().all() == []


# ---------------------------------------------------------------------------
# Directions and tracking links by SMS
# ---------------------------------------------------------------------------
def _accept_pending_offer(ctx, booking_id: str) -> None:
    with ctx.session() as db:
        from app.models import ProviderOffer

        offer = db.execute(
            select(ProviderOffer).where(
                ProviderOffer.booking_id == booking_id,
                ProviderOffer.status == "sent",
            )
        ).scalars().first()
        assert offer is not None
        dispatch.accept_offer(
            db,
            offer.id,
            provider_id=offer.provider_id,
            eta_minutes=20,
            note="test accept",
            timeout_seconds=ctx.settings.offer_timeout_seconds,
            emit=ctx.emit,
            sender=ctx.sender,
            public_base_url=ctx.settings.public_origin,
        )


def test_directions_sms_requires_assigned_provider_then_sends_maps_link(ctx):
    phone = "+234-800-555-0177"
    ids = start_call(ctx, phone=phone)
    reply = say(ctx, ids, "Please text me the directions.")
    assert "don't have a booking with a provider yet" in reply

    ids, booking = drive_roadside_to_offer(ctx, phone=phone)
    assert booking is not None
    reply = say(ctx, ids, "Send me the directions.")
    assert "no provider is assigned" in reply.lower()

    _accept_pending_offer(ctx, booking.id)
    reply = say(ctx, ids, "Please text me the directions.")
    assert "can't send a text right now" in reply.lower()
    assert "Lekki Motorcare (Demo)" in reply
    assert "google.com/maps/dir" in reply

    with ctx.session() as db:
        notification = db.execute(
            select(Notification).order_by(Notification.created_at.desc())
        ).scalars().first()
        assert notification.status == "simulated"
        assert "ONECALL directions to Lekki Motorcare (Demo)" in notification.body
        assert "https://www.google.com/maps/dir/?api=1&origin=" in notification.body
        assert "destination=" in notification.body
        assert len(notification.body) <= 600


def test_tracking_link_sms_flow(ctx):
    ids = start_call(ctx)
    reply = say(ctx, ids, "Text me the tracking link.")
    assert "don't have a booking to track yet" in reply

    ids, booking = drive_roadside_to_offer(ctx)
    reply = say(ctx, ids, "Send me the tracking link.")
    assert "can't send a text right now" in reply
    assert f"/track/{booking.id}" in reply
    with ctx.session() as db:
        notification = db.execute(
            select(Notification).order_by(Notification.created_at.desc())
        ).scalars().first()
        assert notification.body.startswith("ONECALL: Track booking")
        assert f"/track/{booking.id}" in notification.body


# ---------------------------------------------------------------------------
# Inbound SMS during a call
# ---------------------------------------------------------------------------
def _webhook_sms(client, phone: str, body: str, sid: str = "SM-in-1", **extra):
    data = {"From": phone, "To": "+15550001111", "Body": body, "MessageSid": sid, "NumMedia": "0"}
    data.update(extra)
    return client.post("/twilio/sms", data=data)


def test_inbound_sms_webhook_links_to_active_call_and_scripted_agent_uses_it(client, ctx):
    ids = start_call(ctx, phone="+234-800-555-0122")
    reply = say(ctx, ids, "I need a plumber.")
    assert "Which area of Lagos" in reply

    sms = _webhook_sms(client, "+234-800-555-0122", "24 Herbert Macaulay Way, Yaba, Lagos")
    assert sms.status_code == 200
    assert sms.headers["content-type"].startswith("application/xml")
    assert "got your message" in sms.text
    assert "part of your call" in sms.text

    with ctx.session() as db:
        row = db.execute(select(SmsMessage)).scalars().one()
        assert row.body == "24 Herbert Macaulay Way, Yaba, Lagos"
        assert row.call_id == ids["call_id"]
        assert row.conversation_id == ids["conversation_id"]
        assert row.provider_message_sid == "SM-in-1"
        event = db.execute(
            select(ConversationEvent).where(ConversationEvent.role == "caller_sms")
        ).scalars().one()
        assert event.conversation_id == ids["conversation_id"]
        assert event.text == "24 Herbert Macaulay Way, Yaba, Lagos"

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
        result = execute_tool(tool_ctx, "get_caller_messages", {"limit": 3})
        assert result["count"] == 1
        assert result["messages"][0]["linked_to_this_call"] is True

    # Duplicate Twilio webhook delivery is idempotent.
    dup = _webhook_sms(client, "+234-800-555-0122", "24 Herbert Macaulay Way, Yaba, Lagos")
    assert dup.status_code == 200
    with ctx.session() as db:
        assert len(db.execute(select(SmsMessage)).scalars().all()) == 1

    # The scripted agent reads the linked text and searches providers at Yaba.
    reply = say(ctx, ids, "I've texted you my address.")
    assert "Got your text" in reply
    assert "Yaba, Lagos" in reply
    assert "Yaba Pipeworks Plumbing (Demo)" in reply
    state = state_of(ctx, ids)
    assert state["location"]["location_text"] == "Yaba, Lagos"
    assert state["stage"] == "awaiting_approval"


def test_inbound_sms_without_active_call_is_stored_unlinked(client, ctx):
    sms = _webhook_sms(client, "+234-800-555-0199", "Hello ONECALL", sid="SM-in-2", NumMedia="2")
    assert sms.status_code == 200
    assert "message received" in sms.text
    assert "Call ONECALL" in sms.text
    with ctx.session() as db:
        row = db.execute(select(SmsMessage)).scalars().one()
        assert row.call_id is None and row.conversation_id is None
        assert row.media_count == 2
        caller = db.execute(select(Caller).where(Caller.phone == "+234-800-555-0199")).scalars().one()
        assert caller is not None
        events = db.execute(select(ConversationEvent).where(ConversationEvent.role == "caller_sms")).scalars().all()
        assert events == []


def test_inbound_sms_does_not_link_to_a_demo_call(client, ctx):
    session_id = client.post("/api/demo/sessions").json()["session_id"]
    with ctx.session() as db:
        conversation = db.get(Conversation, session_id)
        caller = db.get(Caller, conversation.state["caller_id"])
        demo_phone = caller.phone
    sms = _webhook_sms(client, demo_phone, "not for the demo", sid="SM-in-3")
    assert sms.status_code == 200
    assert "message received" in sms.text
    with ctx.session() as db:
        row = db.execute(select(SmsMessage)).scalars().one()
        assert row.call_id is None and row.conversation_id is None


def test_caller_text_reply_when_no_sms_has_arrived(ctx):
    ids = start_call(ctx, phone="+234-800-555-0123")
    reply = say(ctx, ids, "I texted you.")
    assert "haven't received a text from your number yet" in reply


def test_caller_text_with_non_location_body_is_acknowledged_honestly(ctx):
    ids = start_call(ctx, phone="+234-800-555-0124")
    with ctx.session() as db:
        from app.services import inbound_sms

        inbound_sms.record_inbound_sms(
            db,
            from_number="+234-800-555-0124",
            body="My meter number is 4500123456",
            provider_message_sid="SM-in-loc-1",
        )
    reply = say(ctx, ids, "I texted you the meter number.")
    assert "got your text message" in reply.lower()
    assert "attached to this call" in reply


def test_ops_government_and_sms_endpoints(client, ctx):
    assert client.get("/api/ops/sms").status_code in (401, 403)
    ops = login_headers(client, "ops@onecall.demo")
    guides = client.get("/api/ops/government", headers=ops)
    assert guides.status_code == 200
    assert len(guides.json()["services"]) >= 7
    ids = start_call(ctx, phone="+234-800-555-0155")
    _webhook_sms(client, "+234-800-555-0155", "12 Allen Avenue, Ikeja", sid="SM-in-4")
    sms = client.get("/api/ops/sms", headers=ops).json()["messages"]
    assert sms and sms[0]["body"] == "12 Allen Avenue, Ikeja"
    assert sms[0]["call_id"] == ids["call_id"] and sms[0]["linked_to_call"] is True


def test_llm_history_exposes_inbound_sms_as_caller_context(client, ctx):
    from app.agent.llm_agent import LLMAgent

    ids = start_call(ctx, phone="+234-800-555-0171")
    say(ctx, ids, "Hello")
    sms = _webhook_sms(
        client, "+234-800-555-0171", "Flat 3, 24 Herbert Macaulay Way, Yaba, Lagos", sid="SM-in-hist"
    )
    assert sms.status_code == 200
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
        agent = LLMAgent(ctx.settings, client=object())
        history = agent._history(tool_ctx)
        sms_messages = [
            message
            for message in history
            if message["role"] == "user"
            and message["content"].startswith("[SMS the caller just sent to ONECALL]")
        ]
        assert sms_messages
        assert "Flat 3, 24 Herbert Macaulay Way, Yaba, Lagos" in sms_messages[0]["content"]


# ---------------------------------------------------------------------------
# Personal-assistant memory
# ---------------------------------------------------------------------------
def test_saved_location_is_reused_on_a_later_call(ctx):
    phone = "+234-800-555-0166"
    ids = start_call(ctx, phone=phone)
    say(ctx, ids, "I need an electrician at Yaba.")
    reply = say(ctx, ids, "Yes, please.")
    assert "Yaba Volt Electric (Demo)" in reply
    with ctx.session() as db:
        caller = db.execute(select(Caller).where(Caller.phone == phone)).scalars().one()
        assert caller.saved_location_text == "Yaba, Lagos"
        assert caller.saved_lat is not None and caller.saved_lon is not None

    # Next call from the same number: "use my last location" works.
    ids2 = start_call(ctx, phone=phone)
    reply = say(ctx, ids2, "I need a plumber.")
    assert "Which area of Lagos" in reply
    reply = say(ctx, ids2, "Use my last location.")
    assert "Yaba, Lagos" in reply and "last location" in reply.lower()
    assert "Yaba Pipeworks Plumbing (Demo)" in reply


def test_saved_location_used_when_requested_in_first_utterance(ctx):
    phone = "+234-800-555-0167"
    ids = start_call(ctx, phone=phone)
    say(ctx, ids, "I need an electrician at Yaba.")
    ids2 = start_call(ctx, phone=phone)
    reply = say(ctx, ids2, "I need an electrician at the same place as last time.")
    # "same place"/"last time" are saved-location phrases.
    assert "Which area of Lagos" not in reply
    assert "Yaba, Lagos" in reply
    assert "Yaba Volt Electric (Demo)" in reply


def test_cross_call_booking_update_memory(ctx):
    phone = "+234-800-555-0168"
    ids, booking = drive_roadside_to_offer(ctx, phone=phone)
    _accept_pending_offer(ctx, booking.id)

    ids2 = start_call(ctx, phone=phone)
    reply = say(ctx, ids2, "Any update on my booking?")
    assert "Lekki Motorcare (Demo)" in reply
    assert "has accepted your request" in reply
    assert booking.reference in reply
    state = state_of(ctx, ids2)
    assert state["flow"] == "service"
    assert state["stage"] == "booked"
    assert state["booking_id"] == booking.id
