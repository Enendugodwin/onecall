"""Telephony operations needed for live emergency connection.

The only Twilio REST operations ONECALL performs are:
  * ``calls.create``  — place an outbound call to the emergency destination
                        (bridge / "call on the caller's behalf" mode).
  * ``calls.update``  — redirect the caller back to a safe fallback message if
                        the outbound leg fails, or cancel a ringing outbound leg.

Rerouting the caller's live call ("transfer" mode) needs no REST call: the
Conversation Relay ``end`` handoff returns control to Twilio, whose ``<Connect
action>`` request receives TwiML containing ``<Dial><Number>…``.
"""

from __future__ import annotations

import logging
from typing import Protocol

from ..config import Settings

logger = logging.getLogger("onecall.emergency.telephony")


class TelephonyClient(Protocol):
    def create_call(
        self,
        *,
        to: str,
        from_: str,
        url: str,
        status_callback: str,
        status_callback_events: list[str],
        timeout: int,
    ) -> str:
        """Create an outbound call and return its Twilio Call SID."""
        ...

    def update_call(
        self,
        call_sid: str,
        *,
        twiml: str | None = None,
        status: str | None = None,
    ) -> None:
        """Redirect (``twiml``) or cancel (``status='canceled'``) a live call."""
        ...


class TwilioTelephonyClient:
    """Real implementation backed by the official Twilio REST client."""

    def __init__(self, settings: Settings) -> None:
        from ..twilio_rest import build_twilio_rest_client

        client = build_twilio_rest_client(settings)
        if client is None:  # pragma: no cover - defensive
            raise RuntimeError("Twilio REST credentials are not configured")
        self._client = client

    def create_call(
        self,
        *,
        to: str,
        from_: str,
        url: str,
        status_callback: str,
        status_callback_events: list[str],
        timeout: int,
    ) -> str:
        call = self._client.calls.create(
            to=to,
            from_=from_,
            url=url,
            method="POST",
            status_callback=status_callback,
            status_callback_event=status_callback_events,
            timeout=timeout,
        )
        return str(call.sid)

    def update_call(
        self,
        call_sid: str,
        *,
        twiml: str | None = None,
        status: str | None = None,
    ) -> None:
        kwargs: dict[str, str] = {}
        if twiml is not None:
            kwargs["twiml"] = twiml
        if status is not None:
            kwargs["status"] = status
        if not kwargs:
            return
        self._client.calls(call_sid).update(**kwargs)


def build_telephony_client(settings: Settings) -> TelephonyClient | None:
    """Return a Twilio REST client when REST credentials exist, else ``None``."""
    if settings.twilio_rest_configured:
        try:
            return TwilioTelephonyClient(settings)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not initialise the Twilio telephony client: %s", exc)
    return None
