"""Notification abstraction: Twilio SMS when configured, otherwise a clearly
labelled simulated sender that records every attempt in the database."""

from __future__ import annotations

import logging
from typing import Protocol

from sqlalchemy.orm import Session

from ..config import Settings
from ..enums import NotificationStatus
from ..models import Notification

logger = logging.getLogger("onecall.notifications")


class NotificationSender(Protocol):
    mode: str

    def send(self, to: str, body: str) -> tuple[str, str | None, str | None]:
        """Return ``(status, provider_message_id, error)``."""
        ...


class SimulatedSender:
    """Development sender. Never contacts a real handset; records the attempt."""

    mode = "simulated"

    def send(self, to: str, body: str) -> tuple[str, str | None, str | None]:
        logger.info("SIMULATED SMS to=%s body=%s", _mask_phone(to), body[:120])
        return NotificationStatus.SIMULATED, None, None


class DemoModeSender:
    """Sender used by Demo Mode sessions: never contacts a real handset.

    Every notification is recorded with status ``simulated`` and a
    ``demo-mode`` marker, even when real Twilio SMS is configured.
    """

    mode = "simulated"

    def send(self, to: str, body: str) -> tuple[str, str | None, str | None]:
        logger.info("DEMO-MODE SMS (not sent) to=%s body=%s", _mask_phone(to), body[:120])
        return NotificationStatus.SIMULATED, "demo-mode", None


class TwilioSender:
    mode = "twilio"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.from_number = settings.twilio_phone_number

    def send(self, to: str, body: str) -> tuple[str, str | None, str | None]:
        try:
            from .twilio_rest import build_twilio_rest_client

            client = build_twilio_rest_client(self._settings)
            if client is None:
                return NotificationStatus.FAILED, None, "Twilio REST credentials are not configured"
            message = client.messages.create(
                from_=self.from_number,
                to=to,
                body=body,
            )
            return NotificationStatus.SENT, getattr(message, "sid", None), None
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Twilio SMS failed: %s", exc)
            return NotificationStatus.FAILED, None, str(exc)[:400]


def build_sender(settings: Settings) -> NotificationSender:
    if settings.notifications_mode == "twilio":
        return TwilioSender(settings)
    return SimulatedSender()


def send_notification(
    db: Session,
    sender: NotificationSender,
    *,
    to: str,
    body: str,
    booking_id: str | None = None,
    incident_id: str | None = None,
    channel: str = "sms",
) -> Notification:
    """Send and record a notification. Failures are recorded, never raised."""
    if not to:
        status, provider_id, error = NotificationStatus.FAILED, None, "missing destination"
    else:
        try:
            status, provider_id, error = sender.send(to, body)
        except Exception as exc:  # defensive: sender should not raise
            status, provider_id, error = NotificationStatus.FAILED, None, str(exc)[:400]
    record = Notification(
        channel=channel,
        to_address=to,
        body=body,
        status=str(status),
        provider_message_id=provider_id,
        error=error,
        booking_id=booking_id,
        incident_id=incident_id,
    )
    db.add(record)
    return record


# ---------------------------------------------------------------------------
# Message formatting
# ---------------------------------------------------------------------------
def format_money(amount_minor: int | None, currency: str = "NGN") -> str:
    if amount_minor is None:
        return "price to be confirmed"
    amount = amount_minor / 100
    if float(amount).is_integer():
        formatted = f"{int(amount):,}"
    else:
        formatted = f"{amount:,.2f}"
    symbol = {"NGN": "₦", "USD": "$", "GBP": "£", "EUR": "€"}.get(currency, currency + " ")
    return f"{symbol}{formatted}"


def _mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    if len(digits) <= 4:
        return "****"
    return "*" * max(0, len(digits) - 4) + digits[-4:]


def tracking_url(public_base_url: str, booking_id: str) -> str:
    return f"{public_base_url.rstrip('/')}/track/{booking_id}"


def booking_confirmation_message(
    *, reference: str, provider_name: str, eta_minutes: int | None, amount_minor: int | None,
    currency: str, public_base_url: str, booking_id: str
) -> str:
    eta = f" Estimated arrival about {eta_minutes} minutes." if eta_minutes else ""
    return (
        f"ONECALL: Booking {reference} confirmed with {provider_name}.{eta} "
        f"Quote: {format_money(amount_minor, currency)}. "
        f"Track: {tracking_url(public_base_url, booking_id)}"
    )


def provider_accepted_message(
    *, reference: str, provider_name: str, eta_minutes: int | None, amount_minor: int | None,
    currency: str, public_base_url: str, booking_id: str
) -> str:
    return booking_confirmation_message(
        reference=reference,
        provider_name=provider_name,
        eta_minutes=eta_minutes,
        amount_minor=amount_minor,
        currency=currency,
        public_base_url=public_base_url,
        booking_id=booking_id,
    )


def fallback_offer_message(*, reference: str, previous_provider: str, next_provider: str) -> str:
    return (
        f"ONECALL: {previous_provider} could not take booking {reference}. "
        f"We have offered it to {next_provider} and are waiting for confirmation."
    )


def no_provider_message(*, reference: str) -> str:
    return (
        f"ONECALL: We could not find an available provider for booking {reference}. "
        "A human coordinator has been alerted to help."
    )


def cancellation_message(*, reference: str) -> str:
    return f"ONECALL: Booking {reference} has been cancelled. No charge has been made."


def completion_message(*, reference: str, provider_name: str) -> str:
    return f"ONECALL: Booking {reference} with {provider_name} is complete. Thank you for using ONECALL."


def eta_update_message(*, reference: str, provider_name: str, eta_minutes: int) -> str:
    return f"ONECALL: {provider_name} now estimates arrival in about {eta_minutes} minutes for booking {reference}."
