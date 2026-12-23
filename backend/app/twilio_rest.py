"""Twilio REST client construction.

Twilio supports two credential styles for the REST API:

* **API Key** (``TWILIO_API_KEY`` starts with ``SK`` + ``TWILIO_API_SECRET``) with
  the owning ``TWILIO_ACCOUNT_SID`` — recommended; scoped to the account and
  revocable without touching the account auth token.
* **Account SID + Auth Token** — legacy style, also required for
  ``X-Twilio-Signature`` webhook validation (Twilio signs with the Auth Token).

The API key cannot be used to discover the Account SID (Twilio answers 70004),
so ``TWILIO_ACCOUNT_SID`` must always be set explicitly.
"""

from __future__ import annotations

import logging

from .config import Settings

logger = logging.getLogger("onecall.twilio")


def build_twilio_rest_client(settings: Settings):
    """Return a configured ``twilio.rest.Client`` or ``None``."""
    if not settings.twilio_account_sid:
        return None
    try:
        from twilio.rest import Client
    except Exception as exc:  # pragma: no cover - package is a hard dependency
        logger.warning("Twilio SDK unavailable: %s", exc)
        return None
    if settings.twilio_api_key and settings.twilio_api_secret:
        # API key auth: username = SK…, password = API key secret, account_sid = AC…
        return Client(
            settings.twilio_api_key,
            settings.twilio_api_secret,
            settings.twilio_account_sid,
        )
    if settings.twilio_auth_token:
        return Client(settings.twilio_account_sid, settings.twilio_auth_token)
    return None
