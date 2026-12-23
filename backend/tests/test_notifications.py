"""Notification formatting and delivery-attempt recording."""

from __future__ import annotations

from sqlalchemy import select

from app.enums import NotificationStatus
from app.models import Notification
from app.services import notifications as notif
from app.services.notifications import (
    SimulatedSender,
    TwilioSender,
    build_sender,
    send_notification,
)


class ExplodingSender:
    mode = "test"

    def send(self, to, body):
        raise RuntimeError("gateway down")


class FailingSender:
    mode = "test"

    def send(self, to, body):
        return NotificationStatus.FAILED, None, "invalid number"


def test_format_money():
    assert notif.format_money(1_500_000, "NGN") == "₦15,000"
    assert notif.format_money(85_000, "NGN") == "₦850"
    assert notif.format_money(123_456, "NGN") == "₦1,234.56"
    assert notif.format_money(2000, "USD") == "$20"
    assert notif.format_money(None) == "price to be confirmed"


def test_message_formatting_includes_reference_and_tracking_link():
    body = notif.provider_accepted_message(
        reference="OC-ABC234",
        provider_name="Lekki Motorcare (Demo)",
        eta_minutes=25,
        amount_minor=1_500_000,
        currency="NGN",
        public_base_url="https://onecall.example.com/",
        booking_id="booking-1",
    )
    assert "OC-ABC234" in body
    assert "Lekki Motorcare (Demo)" in body
    assert "25 minutes" in body
    assert "₦15,000" in body
    assert "https://onecall.example.com/track/booking-1" in body
    assert notif.cancellation_message(reference="OC-ABC234").startswith("ONECALL: Booking OC-ABC234 has been cancelled")
    assert "could not take booking" in notif.fallback_offer_message(
        reference="OC-ABC234", previous_provider="A", next_provider="B"
    )
    assert "complete" in notif.completion_message(reference="OC-ABC234", provider_name="A")
    assert "20 minutes" in notif.eta_update_message(reference="OC-ABC234", provider_name="A", eta_minutes=20)


def test_simulated_sender_records_attempt(ctx):
    sender = SimulatedSender()
    with ctx.session() as db:
        record = send_notification(db, sender, to="+234-800-555-0100", body="hello", booking_id="b1")
        assert record.status == NotificationStatus.SIMULATED
        assert record.channel == "sms"
    with ctx.session() as db:
        rows = db.execute(select(Notification).where(Notification.booking_id == "b1")).scalars().all()
        assert len(rows) == 1


def test_failed_delivery_is_recorded_not_raised(ctx):
    with ctx.session() as db:
        record = send_notification(db, ExplodingSender(), to="+234-800-555-0100", body="hello")
        assert record.status == NotificationStatus.FAILED
        assert "gateway down" in record.error

        record2 = send_notification(db, FailingSender(), to="+234-800-555-0100", body="hello")
        assert record2.status == NotificationStatus.FAILED
        assert record2.error == "invalid number"

        record3 = send_notification(db, SimulatedSender(), to="", body="hello")
        assert record3.status == NotificationStatus.FAILED
        assert record3.error == "missing destination"


def test_sender_selection_by_configuration(settings):
    simulated = build_sender(settings)
    assert isinstance(simulated, SimulatedSender)
    assert simulated.mode == "simulated"

    twilio_settings = settings.model_copy(
        update={
            "twilio_account_sid": "AC-test",
            "twilio_auth_token": "token",
            "twilio_phone_number": "+15550001111",
        }
    )
    sender = build_sender(twilio_settings)
    assert isinstance(sender, TwilioSender)
    assert sender.mode == "twilio"
    assert sender.from_number == "+15550001111"


def test_api_key_credentials_enable_rest_features_without_auth_token(settings):
    from app.voice.emergency_connector import TwilioTelephonyClient, build_telephony_client

    s = settings.model_copy(
        update={
            "twilio_account_sid": "AC-test",
            "twilio_api_key": "SK-test",
            "twilio_api_secret": "secret",
            "twilio_auth_token": "",
            "twilio_phone_number": "+15550001111",
            "emergency_connect_mode": "transfer",
            "emergency_destination_numbers": "+2348000000112",
            "call_routing_mode": "bridge",
        }
    )
    assert s.twilio_rest_configured is True
    assert s.notifications_mode == "twilio"
    assert s.resolved_emergency_connect_mode == "transfer"
    assert s.resolved_call_routing_mode == "bridge"
    # Webhook signature validation still needs the account Auth Token.
    assert s.signature_validation_active is False
    assert isinstance(build_sender(s), TwilioSender)
    assert isinstance(build_telephony_client(s), TwilioTelephonyClient)
    # REST credentials alone (no phone number) are not enough for SMS/live modes.
    bare = s.model_copy(update={"twilio_phone_number": ""})
    assert bare.twilio_rest_configured is True
    assert bare.notifications_mode == "simulated"
    assert bare.resolved_emergency_connect_mode == "simulated"
    assert bare.resolved_call_routing_mode == "simulated"
    # API key without its secret is not treated as configured.
    incomplete = s.model_copy(update={"twilio_api_secret": ""})
    assert incomplete.twilio_rest_configured is False
    assert incomplete.notifications_mode == "simulated"


def test_notification_failure_does_not_break_booking_acceptance(ctx):
    from app.services import dispatch
    from app.services.location import geocode_text
    from app.services import providers

    lok = geocode_text("Lekki-Epe Expressway")
    with ctx.session() as db:
        from app.models import Caller

        caller = Caller(phone="+234-800-555-0700")
        db.add(caller)
        db.flush()
        request = dispatch.create_service_request(
            db,
            caller_id=caller.id,
            service_type="mechanic",
            description="breakdown",
            location_text=lok.location_text,
            lat=lok.lat,
            lon=lok.lon,
        )
        candidate = providers.search_providers(db, "mechanic", lok.lat, lok.lon)[0]
        dispatch.record_caller_approval(
            db,
            request,
            approved=True,
            provider_id=candidate.provider_id,
            amount_minor=candidate.amount_minor,
        )
        booking, offer = dispatch.send_provider_offer(db, service_request=request, candidate=candidate)
        # The sender explodes, yet acceptance still succeeds and the failure is recorded.
        accepted = dispatch.accept_offer(
            db, offer.id, provider_id=offer.provider_id, sender=ExplodingSender()
        )
        assert accepted.status == "PROVIDER_ACCEPTED"
        rows = db.execute(select(Notification).where(Notification.booking_id == booking.id)).scalars().all()
        assert len(rows) == 1 and rows[0].status == NotificationStatus.FAILED
