"""Twilio webhook signature validation."""

from __future__ import annotations

from twilio.request_validator import RequestValidator


def compute_signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    return RequestValidator(auth_token).compute_signature(url, params)


def validate_twilio_signature(
    *,
    auth_token: str,
    url: str,
    params: dict[str, str],
    signature: str | None,
) -> bool:
    """Validate ``X-Twilio-Signature`` against the public URL and form params."""
    if not auth_token or not signature:
        return False
    try:
        return bool(RequestValidator(auth_token).validate(url, params, signature))
    except Exception:
        return False


def validate_websocket_signature(
    *,
    auth_token: str,
    url: str,
    signature: str | None,
) -> bool:
    """Validate the signature Twilio sends on the WebSocket upgrade.

    Twilio signs the full WebSocket URL, including its query string.
    """
    if not auth_token or not signature:
        return False
    # Twilio signs the full WebSocket URL (including any query string) as-is,
    # with no form parameters.
    try:
        return bool(RequestValidator(auth_token).validate(url, {}, signature))
    except Exception:
        return False


def public_url(public_origin: str, path: str, query_string: str | bytes = "") -> str:
    if isinstance(query_string, bytes):
        query_string = query_string.decode("latin-1")
    url = f"{public_origin.rstrip('/')}{path}"
    if query_string:
        url += "?" + query_string.lstrip("?")
    return url
