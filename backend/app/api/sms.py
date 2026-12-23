"""Twilio SMS webhook: inbound texts from callers to the ONECALL number.

Callers can text a long address, landmark, ID number or detailed request while
on a call. The message is stored, linked to their active call/conversation and
exposed to the assistant (conversation history + ``get_caller_messages``).
"""

from __future__ import annotations

import asyncio
from xml.sax.saxutils import escape

from fastapi import APIRouter, Request, Response

from ..context import AppContext
from ..services import inbound_sms
from .deps import get_ctx
from .voice import _validated_form

router = APIRouter(tags=["voice"])


def _sms_twiml(reply: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{escape(reply)}</Message></Response>"
    )


def record_and_build_reply(ctx: AppContext, params: dict[str, str]) -> dict:
    """Store the inbound SMS, emit a dashboard event and build the TwiML reply."""
    media_count = 0
    try:
        media_count = int(params.get("NumMedia") or 0)
    except (TypeError, ValueError):
        media_count = 0
    with ctx.session() as db:
        result = inbound_sms.record_inbound_sms(
            db,
            from_number=params.get("From") or "",
            to_number=params.get("To") or "",
            body=params.get("Body") or "",
            provider_message_sid=params.get("MessageSid") or params.get("SmsSid"),
            media_count=media_count,
        )
    if not result.get("duplicate"):
        ctx.emit(
            {
                "type": "sms.received",
                "sms_id": result["id"],
                "call_id": result.get("call_id"),
                "conversation_id": result.get("conversation_id"),
                "linked_to_call": result.get("linked_to_call"),
            }
        )
    if result.get("linked_to_call"):
        reply = (
            "ONECALL: got your message — it's now part of your call. "
            "Tell the assistant you've sent it."
        )
    else:
        reply = (
            "ONECALL: message received. "
            "Call ONECALL and the assistant can use the information you texted."
        )
    return {**result, "twiml": _sms_twiml(reply)}


@router.post("/twilio/sms")
async def inbound_sms_webhook(request: Request) -> Response:
    """Twilio Messaging webhook for inbound SMS to the ONECALL number."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    result = await asyncio.to_thread(record_and_build_reply, ctx, params)
    return Response(content=result["twiml"], media_type="application/xml")
