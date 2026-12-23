"""Conversation tests for the deterministic (scripted) telephone dialogue."""

from __future__ import annotations

from sqlalchemy import select

from app.enums import BookingStatus, ServiceRequestStatus
from app.models import Booking, DispatchEvent, Notification, ProviderOffer, ServiceRequest
from app.services import dispatch

from helpers import drive_roadside_to_offer, say, start_call, state_of


def test_full_roadside_flow_reports_acceptance_only_after_db_acceptance(ctx):
    ids, booking = drive_roadside_to_offer(ctx)
    assert booking is not None
    assert booking.status == BookingStatus.OFFERED_TO_PROVIDER
    assert booking.provider.business_name == "Lekki Motorcare (Demo)"
    state = state_of(ctx, ids)
    assert state["booking_id"] == booking.id
    assert state["offer_id"]

    # Before the provider responds the agent must stay honest.
    reply = say(ctx, ids, "Did they accept?")
    lowered = reply.lower()
    assert "haven't confirmed" in lowered
    assert "accepted" not in lowered
    assert "lekki motorcare" in lowered

    # Provider accepts -> DB event -> agent can now confirm.
    with ctx.session() as db:
        offer = db.get(ProviderOffer, state["offer_id"])
        dispatch.accept_offer(
            db,
            offer.id,
            provider_id=offer.provider_id,
            emit=ctx.emit,
            sender=ctx.sender,
            public_base_url=ctx.settings.public_origin,
        )

    reply = say(ctx, ids, "Did they accept?")
    lowered = reply.lower()
    assert "has accepted your request" in lowered
    assert "25 minutes" in reply
    assert booking.reference in reply
    assert "sent the confirmation" in lowered
    assert state_of(ctx, ids)["stage"] == "booked"

    with ctx.session() as db:
        notes = db.execute(select(Notification)).scalars().all()
        assert any(booking.reference in n.body and n.status == "simulated" for n in notes)


def test_home_services_electrician_flow(ctx):
    ids = start_call(ctx, phone="+234-800-555-0202")
    reply = say(ctx, ids, "I need an electrician today at Yaba.")
    assert "Yaba Volt Electric (Demo)" in reply
    assert "demo providers" in reply.lower()
    assert "8,500 naira" in reply
    assert "if they accept" in reply.lower()
    assert state_of(ctx, ids)["stage"] == "awaiting_approval"

    reply = say(ctx, ids, "Yes, please.")
    lowered = reply.lower()
    assert "sent to yaba volt electric (demo)" in lowered
    assert "haven't accepted yet" in lowered
    state = state_of(ctx, ids)
    assert state["stage"] == "awaiting_provider"
    with ctx.session() as db:
        booking = db.get(Booking, state["booking_id"])
        assert booking.status == BookingStatus.OFFERED_TO_PROVIDER
        assert booking.service_type == "electrician"
        assert booking.provider.business_name == "Yaba Volt Electric (Demo)"


def test_caller_can_correct_location_before_approval(ctx):
    ids = start_call(ctx, phone="+234-800-555-0203")
    say(ctx, ids, "My car broke down around Lekki-Epe Expressway.")
    reply = say(ctx, ids, "Yes, I'm safe.")
    assert "Lekki Motorcare (Demo)" in reply

    reply = say(ctx, ids, "Actually, I'm in Yaba.")
    lowered = reply.lower()
    assert "updated your location to yaba, lagos" in lowered
    assert "surulere breakdown pros (demo)" in lowered
    state = state_of(ctx, ids)
    assert state["location"]["location_text"] == "Yaba, Lagos"
    assert state["selected_candidate"]["business_name"] == "Surulere Breakdown Pros (Demo)"


def test_caller_declining_quote_creates_no_booking(ctx):
    ids = start_call(ctx, phone="+234-800-555-0204")
    say(ctx, ids, "My car broke down around Lekki-Epe Expressway.")
    say(ctx, ids, "Yes, I'm safe.")
    reply = say(ctx, ids, "No, thanks.")
    assert "won't send the request" in reply
    state = state_of(ctx, ids)
    assert state["stage"] == "declined"
    with ctx.session() as db:
        assert db.execute(select(Booking)).scalars().all() == []
        request = db.get(ServiceRequest, state["service_request_id"])
        assert request.status == ServiceRequestStatus.CANCELLED
        assert request.approval_status == "declined"


def test_provider_decline_and_fallback_reported_honestly(ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0205")
    state = state_of(ctx, ids)
    with ctx.session() as db:
        offer = db.get(ProviderOffer, state["offer_id"])
        result = dispatch.decline_offer(
            db,
            offer.id,
            provider_id=offer.provider_id,
            reason="busy",
            emit=ctx.emit,
            sender=ctx.sender,
            public_base_url=ctx.settings.public_origin,
        )
        next_offer_id = result["next_offer"].id

    reply = say(ctx, ids, "Any update?")
    lowered = reply.lower()
    assert "first provider didn't take the request" in lowered
    assert "ajah express mechanics (demo)" in lowered
    assert "haven't confirmed" in lowered
    assert "accepted" not in lowered

    # Second provider accepts; the caller is told the truth.
    with ctx.session() as db:
        next_offer = db.get(ProviderOffer, next_offer_id)
        dispatch.accept_offer(
            db,
            next_offer.id,
            provider_id=next_offer.provider_id,
            sender=ctx.sender,
            public_base_url=ctx.settings.public_origin,
            emit=ctx.emit,
        )
    reply = say(ctx, ids, "Any update?")
    assert "Ajah Express Mechanics (Demo) has accepted" in reply
    assert booking.reference in reply


def test_multi_intent_request_handles_electrician_then_clinic(ctx):
    ids = start_call(ctx, phone="+234-800-555-0206")
    reply = say(
        ctx,
        ids,
        "I need an electrician today, and I also want to know where I can get a nearby clinic appointment.",
    )
    assert "which area of lagos" in reply.lower()
    assert "clinic" not in reply.lower()  # info answered after the primary options

    reply = say(ctx, ids, "I'm in Yaba.")
    lowered = reply.lower()
    assert "yaba volt electric (demo)" in lowered
    assert "clinic" in lowered
    assert "demo health clinic" in lowered
    assert "demo information only" in lowered


def test_no_provider_available_escalates_without_booking(ctx):
    ids = start_call(ctx, phone="+234-800-555-0207")
    reply = say(ctx, ids, "I need an electrician at Festac Town.")
    lowered = reply.lower()
    assert "couldn't find an available demo electrician" in lowered
    assert "human coordinator" in lowered
    assert state_of(ctx, ids)["stage"] == "no_provider"
    with ctx.session() as db:
        assert db.execute(select(Booking)).scalars().all() == []
        events = db.execute(select(DispatchEvent).where(DispatchEvent.event_type == "escalated_to_human")).scalars().all()
        assert len(events) >= 1


def test_cancel_booking_flow(ctx):
    ids, booking = drive_roadside_to_offer(ctx, phone="+234-800-555-0208")
    reply = say(ctx, ids, "Please cancel my booking.")
    assert "has been cancelled" in reply.lower()
    assert booking.reference in reply
    with ctx.session() as db:
        refreshed = db.get(Booking, booking.id)
        assert refreshed.status == BookingStatus.CANCELLED
        offer = db.get(ProviderOffer, state_of(ctx, ids)["offer_id"])
        assert offer.status == "cancelled"
        notes = db.execute(select(Notification).where(Notification.booking_id == booking.id)).scalars().all()
        assert any("cancelled" in n.body.lower() for n in notes)


def test_greetings_unknown_requests_and_human_handoff(ctx):
    ids = start_call(ctx, phone="+234-800-555-0209")
    assert "onecall" in say(ctx, ids, "Hello").lower()
    fallback = say(ctx, ids, "I need something.")
    assert "mechanic" in fallback.lower() and "electrician" in fallback.lower()
    human = say(ctx, ids, "I want to speak to a human.")
    assert "human coordinator" in human.lower()
    what = say(ctx, ids, "What can you do?")
    assert "tow" in what.lower() or "towing" in what.lower()


def test_emergency_interrupts_an_ongoing_service_flow(ctx):
    ids = start_call(ctx, phone="+234-800-555-0210")
    say(ctx, ids, "I need an electrician at Yaba.")
    reply = say(ctx, ids, "My father can't breathe.")
    lowered = reply.lower()
    assert "112" in reply
    assert "simulated" in lowered
    assert state_of(ctx, ids)["flow"] == "emergency"
    with ctx.session() as db:
        assert db.execute(select(Booking)).scalars().all() == []
