"""Booking lifecycle state machine and dispatch / fallback / timeout tests."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.enums import BookingStatus, NotificationStatus, OfferStatus, ServiceRequestStatus
from app.models import Booking, DispatchEvent, Notification, ProviderOffer, Provider
from app.services import dispatch, notifications, providers
from app.services.dispatch import DispatchError
from app.services.location import geocode_text

LEKKI = geocode_text("Lekki-Epe Expressway")


class RecordingSender:
    mode = "test"

    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, body: str):
        self.sent.append((to, body))
        return NotificationStatus.SIMULATED, None, None


def make_request(db, caller_id=None):
    from app.models import Caller

    caller = db.get(Caller, caller_id) if caller_id else None
    if caller is None:
        caller = db.query(Caller).filter_by(phone="+234-800-555-0100").one_or_none()
    if caller is None:
        caller = Caller(phone="+234-800-555-0100")
        db.add(caller)
        db.flush()
    return dispatch.create_service_request(
        db,
        caller_id=caller.id,
        service_type="mechanic",
        description="Car broke down",
        location_text=LEKKI.location_text,
        lat=LEKKI.lat,
        lon=LEKKI.lon,
    )


def candidates(db):
    return providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon)


def approve(db, request, candidate):
    dispatch.record_caller_approval(
        db,
        request,
        approved=True,
        provider_id=candidate.provider_id,
        amount_minor=candidate.amount_minor,
        currency=candidate.currency,
        eta_minutes=candidate.eta_minutes,
    )
    return candidate


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------
def test_allowed_and_disallowed_transitions():
    assert dispatch.can_transition(BookingStatus.DRAFT, BookingStatus.PENDING_CALLER_APPROVAL)
    assert dispatch.can_transition(BookingStatus.OFFERED_TO_PROVIDER, BookingStatus.PROVIDER_ACCEPTED)
    assert dispatch.can_transition(BookingStatus.PROVIDER_ACCEPTED, BookingStatus.PROVIDER_EN_ROUTE)
    assert dispatch.can_transition(BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED)
    assert not dispatch.can_transition(BookingStatus.DRAFT, BookingStatus.PROVIDER_ACCEPTED)
    assert not dispatch.can_transition(BookingStatus.COMPLETED, BookingStatus.IN_PROGRESS)
    assert not dispatch.can_transition(BookingStatus.CANCELLED, BookingStatus.APPROVED)
    for terminal in (
        BookingStatus.COMPLETED,
        BookingStatus.CANCELLED,
        BookingStatus.REJECTED,
        BookingStatus.EXPIRED,
    ):
        assert dispatch.ALLOWED_TRANSITIONS[terminal] == set()


# ---------------------------------------------------------------------------
# Approval + offer creation
# ---------------------------------------------------------------------------
def test_offer_without_caller_approval_is_rejected(ctx):
    with ctx.session() as db:
        request = make_request(db)
        candidate = candidates(db)[0]
        with pytest.raises(DispatchError) as excinfo:
            dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        assert excinfo.value.code == "caller_approval_required"
        assert db.execute(select(Booking)).scalars().all() == []


def test_offer_with_mismatched_provider_or_amount_is_rejected(ctx):
    with ctx.session() as db:
        request = make_request(db)
        matches = candidates(db)
        dispatch.record_caller_approval(
            db,
            request,
            approved=True,
            provider_id=matches[0].provider_id,
            amount_minor=matches[0].amount_minor,
            currency="NGN",
        )
        with pytest.raises(DispatchError) as excinfo:
            dispatch.send_provider_offer(db, service_request=request, candidate=matches[1])
        assert excinfo.value.code == "approval_mismatch"

        request2 = make_request(db)
        dispatch.record_caller_approval(
            db,
            request2,
            approved=True,
            provider_id=matches[0].provider_id,
            amount_minor=matches[0].amount_minor - 1,
        )
        with pytest.raises(DispatchError) as excinfo:
            dispatch.send_provider_offer(db, service_request=request2, candidate=matches[0])
        assert excinfo.value.code == "approval_mismatch"


def test_approved_offer_creates_booking_and_events(ctx):
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)

        assert booking.status == BookingStatus.OFFERED_TO_PROVIDER
        assert booking.provider_id == candidate.provider_id
        assert booking.amount_minor == candidate.amount_minor
        assert booking.approved_at is not None
        assert offer.status == OfferStatus.SENT
        assert offer.provider_id == candidate.provider_id
        assert offer.expires_at > offer.sent_at

        event_types = [
            e.event_type
            for e in db.execute(
                select(DispatchEvent).where(DispatchEvent.booking_id == booking.id).order_by(DispatchEvent.created_at)
            ).scalars()
        ]
        for expected in ("booking_created", "booking_approved", "booking_offered", "offer_sent"):
            assert expected in event_types
        approval_events = db.execute(
            select(DispatchEvent).where(
                DispatchEvent.service_request_id == request.id, DispatchEvent.event_type == "caller_approved"
            )
        ).scalars().all()
        assert len(approval_events) == 1


def test_offer_is_idempotent(ctx):
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking1, offer1 = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        booking2, offer2 = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        assert booking1.id == booking2.id
        assert offer1.id == offer2.id
        assert len(db.execute(select(ProviderOffer)).scalars().all()) == 1
        assert len(db.execute(select(Booking)).scalars().all()) == 1


def test_decline_then_fallback_chain_until_exhausted(ctx):
    sender = RecordingSender()
    with ctx.session() as db:
        request = make_request(db)
        matches = candidates(db)
        assert len(matches) >= 3
        candidate = approve(db, request, matches[0])
        booking, offer1 = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        assert offer1.provider_id == matches[0].provider_id

        # Wrong provider cannot decline someone else's offer.
        with pytest.raises(DispatchError) as excinfo:
            dispatch.decline_offer(db, offer1.id, provider_id=matches[1].provider_id)
        assert excinfo.value.code == "forbidden"

        # First provider declines -> fallback to the second.
        result = dispatch.decline_offer(
            db, offer1.id, provider_id=offer1.provider_id, reason="busy", sender=sender
        )
        assert result["offer"].status == OfferStatus.DECLINED
        offer2 = result["next_offer"]
        assert offer2 is not None
        assert offer2.provider_id == matches[1].provider_id
        assert offer2.status == OfferStatus.SENT
        assert result["booking"].status == BookingStatus.OFFERED_TO_PROVIDER
        assert sender.sent and "could not take booking" in sender.sent[-1][1]

        # Second declines -> third.
        result2 = dispatch.decline_offer(
            db, offer2.id, provider_id=offer2.provider_id, reason="no capacity", sender=sender
        )
        offer3 = result2["next_offer"]
        assert offer3 is not None and offer3.provider_id == matches[2].provider_id

        # Third declines -> no more suitable providers -> EXPIRED, escalated.
        result3 = dispatch.decline_offer(
            db, offer3.id, provider_id=offer3.provider_id, reason="busy", sender=sender
        )
        assert result3["next_offer"] is None
        booking = db.get(Booking, booking.id)
        assert booking.status == BookingStatus.EXPIRED
        assert db.get(type(request), request.id).status == ServiceRequestStatus.ESCALATED
        assert "could not find an available provider" in sender.sent[-1][1].lower()

        events = [e.event_type for e in db.execute(select(DispatchEvent).where(DispatchEvent.booking_id == booking.id)).scalars()]
        assert events.count("provider_declined") == 3
        assert "fallback_offer_sent" in events
        assert "no_provider_available" in events


def test_accept_flow_and_notification(ctx):
    sender = RecordingSender()
    with ctx.session() as db:
        request = make_request(db)
        matches = candidates(db)
        candidate = approve(db, request, matches[0])
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)

        with pytest.raises(DispatchError) as excinfo:
            dispatch.accept_offer(db, offer.id, provider_id=matches[1].provider_id)
        assert excinfo.value.code == "forbidden"

        accepted = dispatch.accept_offer(
            db,
            offer.id,
            provider_id=offer.provider_id,
            eta_minutes=20,
            sender=sender,
            public_base_url="https://onecall.example.com",
        )
        assert accepted.status == BookingStatus.PROVIDER_ACCEPTED
        assert accepted.eta_minutes == 20
        assert accepted.accepted_at is not None
        assert accepted.provider.business_name == "Lekki Motorcare (Demo)"
        assert db.get(ProviderOffer, offer.id).status == OfferStatus.ACCEPTED

        notes = db.execute(select(Notification)).scalars().all()
        assert len(notes) == 1
        assert notes[0].status == NotificationStatus.SIMULATED
        assert booking.reference in notes[0].body
        assert "Lekki Motorcare" in notes[0].body
        assert "https://onecall.example.com/track/" in notes[0].body
        assert sender.sent[0][0] == "+234-800-555-0100" or sender.sent[0][0].startswith("+234")

        # Re-accepting the same offer is rejected.
        with pytest.raises(DispatchError) as excinfo:
            dispatch.accept_offer(db, offer.id, provider_id=offer.provider_id)
        assert excinfo.value.code == "offer_not_open"


def test_expired_offer_is_not_accepted(ctx):
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        # Simulate the acceptance window having passed.
        db.get(ProviderOffer, offer.id).expires_at = dispatch.utcnow() - timedelta(seconds=1)
        with pytest.raises(DispatchError) as excinfo:
            dispatch.accept_offer(db, offer.id, provider_id=offer.provider_id)
        assert excinfo.value.code == "offer_expired"
        assert db.get(ProviderOffer, offer.id).status == OfferStatus.EXPIRED


def test_timeout_triggers_fallback_to_next_provider(ctx):
    sender = RecordingSender()
    with ctx.session() as db:
        request = make_request(db)
        matches = candidates(db)
        candidate = approve(db, request, matches[0])
        booking, offer1 = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)

        # Nothing expires before the deadline.
        assert dispatch.expire_overdue_offers(db, now=offer1.expires_at - timedelta(seconds=5), sender=sender) == []

        results = dispatch.expire_overdue_offers(
            db, now=offer1.expires_at + timedelta(seconds=1), sender=sender
        )
        assert len(results) == 1
        assert results[0]["offer_id"] == offer1.id
        assert results[0]["next_offer_id"] is not None
        assert results[0]["booking_status"] == BookingStatus.OFFERED_TO_PROVIDER

        offers = db.execute(
            select(ProviderOffer).where(ProviderOffer.booking_id == booking.id).order_by(ProviderOffer.sequence)
        ).scalars().all()
        assert [o.status for o in offers] == [OfferStatus.EXPIRED, OfferStatus.SENT]
        assert offers[1].provider_id == matches[1].provider_id
        events = [e.event_type for e in db.execute(select(DispatchEvent).where(DispatchEvent.booking_id == booking.id)).scalars()]
        assert "offer_expired" in events
        assert "fallback_offer_sent" in events


def test_provider_status_updates_and_completion(ctx):
    sender = RecordingSender()
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        dispatch.accept_offer(db, offer.id, provider_id=offer.provider_id, sender=sender)

        # Cannot skip straight to completed.
        with pytest.raises(DispatchError) as excinfo:
            dispatch.provider_update_booking_status(
                db, booking.id, provider_id=offer.provider_id, new_status=BookingStatus.COMPLETED
            )
        assert excinfo.value.code == "invalid_transition"

        # Providers cannot set arbitrary statuses.
        with pytest.raises(DispatchError) as excinfo:
            dispatch.provider_update_booking_status(
                db, booking.id, provider_id=offer.provider_id, new_status=BookingStatus.CANCELLED
            )
        assert excinfo.value.code == "invalid_status"

        other = candidates(db)[1]
        with pytest.raises(DispatchError) as excinfo:
            dispatch.provider_update_booking_status(
                db, booking.id, provider_id=other.provider_id, new_status=BookingStatus.PROVIDER_EN_ROUTE
            )
        assert excinfo.value.code == "forbidden"

        provider = db.get(Provider, offer.provider_id)
        before_jobs = provider.completed_jobs
        for status in (
            BookingStatus.PROVIDER_EN_ROUTE,
            BookingStatus.PROVIDER_ARRIVED,
            BookingStatus.IN_PROGRESS,
            BookingStatus.COMPLETED,
        ):
            updated = dispatch.provider_update_booking_status(
                db,
                booking.id,
                provider_id=offer.provider_id,
                new_status=status,
                sender=sender,
            )
            assert updated.status == status
        assert updated.completed_at is not None
        assert provider.completed_jobs == before_jobs + 1
        assert "is complete" in sender.sent[-1][1]


def test_cancel_booking_cancels_open_offers(ctx):
    sender = RecordingSender()
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)

        cancelled = dispatch.cancel_booking(db, booking.id, actor="caller", reason="changed my mind", sender=sender)
        assert cancelled.status == BookingStatus.CANCELLED
        assert db.get(ProviderOffer, offer.id).status == OfferStatus.CANCELLED
        assert "cancelled" in sender.sent[-1][1].lower()

        # Accepting after cancellation fails; cancelling again fails.
        with pytest.raises(DispatchError) as excinfo:
            dispatch.accept_offer(db, offer.id, provider_id=offer.provider_id)
        assert excinfo.value.code == "offer_not_open"
        with pytest.raises(DispatchError) as excinfo:
            dispatch.cancel_booking(db, booking.id)
        assert excinfo.value.code == "booking_closed"


def test_idempotency_key_prevents_duplicate_service_requests(ctx):
    with ctx.session() as db:
        request = make_request(db, caller_id="missing")
        caller_id = request.caller_id
        first = dispatch.create_service_request(
            db, caller_id=caller_id, service_type="mechanic", idempotency_key="key-123"
        )
        second = dispatch.create_service_request(
            db, caller_id=caller_id, service_type="mechanic", idempotency_key="key-123"
        )
        assert first.id == second.id
        keys = [r.idempotency_key for r in db.execute(select(type(first))).scalars().all()]
        assert keys.count("key-123") == 1


def test_serialize_booking_public_hides_private_fields(ctx):
    with ctx.session() as db:
        request = make_request(db)
        candidate = approve(db, request, candidates(db)[0])
        booking, _ = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        public = dispatch.serialize_booking(db, booking, include_events=True, public=True)
        assert "amount_display" in public
        assert public["caller"]["phone_masked"].endswith("0100")
        assert public["provider"]["business_name"] == "Lekki Motorcare (Demo)"
        assert public["events"]
        internal = dispatch.serialize_booking(db, booking)
        assert internal["provider"]["contact_phone"]
