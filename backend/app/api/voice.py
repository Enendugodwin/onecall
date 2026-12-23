"""Twilio Voice HTTP webhooks: incoming call TwiML, connect action, call status."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select

from ..context import AppContext
from ..models import Call
from ..voice.signatures import public_url, validate_twilio_signature
from ..voice.twiml import build_connect_action_twiml, build_incoming_call_twiml
from .deps import get_ctx

router = APIRouter(tags=["voice"])


async def _validated_form(request: Request, ctx: AppContext) -> dict[str, str]:
    form = await request.form()
    params = {key: str(value) for key, value in form.items()}
    if ctx.settings.signature_validation_active:
        url = public_url(ctx.settings.public_origin, request.url.path, request.url.query)
        signature = request.headers.get("X-Twilio-Signature")
        if not validate_twilio_signature(
            auth_token=ctx.settings.twilio_auth_token,
            url=url,
            params=params,
            signature=signature,
        ):
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")
    return params


@router.post("/twiml")
async def incoming_call(request: Request) -> Response:
    """Twilio Voice webhook. Returns TwiML that opens a Conversation Relay session."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    twiml = build_incoming_call_twiml(ctx.settings, from_number=params.get("From"))
    return Response(content=twiml, media_type="application/xml")


@router.post("/twiml/connect-action")
async def connect_action(request: Request) -> Response:
    """Twilio calls this when the Conversation Relay session ends."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    call_sid = params.get("CallSid")
    if call_sid and params.get("SessionStatus") in ("ended", "completed", "failed"):
        with ctx.session() as db:
            call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()
            if call is not None and call.status == "in_progress":
                from ..timeutil import utcnow

                call.status = "completed"
                call.ended_at = utcnow()
    return Response(content=build_connect_action_twiml(), media_type="application/xml")


@router.post("/voice/status")
async def voice_status(request: Request) -> Response:
    """Optional Twilio call status callback."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    call_sid = params.get("CallSid")
    call_status = (params.get("CallStatus") or "").lower()
    if call_sid and call_status:
        with ctx.session() as db:
            call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()
            if call is not None:
                from ..timeutil import utcnow

                if call_status in ("completed", "busy", "failed", "no-answer", "canceled"):
                    call.status = "completed" if call_status == "completed" else "failed"
                    call.ended_at = call.ended_at or utcnow()
                elif call_status in ("in-progress", "ringing", "queued"):
                    call.status = "in_progress"
    return Response(status_code=204)
