"""Twilio Voice HTTP webhooks: incoming call TwiML, handoff connections, call status."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import select

from ..context import AppContext
from ..models import Call
from ..services.emergency_connect import verify_action_token
from ..voice import handoff_flow
from ..voice.signatures import public_url, validate_twilio_signature
from ..voice.twiml import build_connect_action_twiml, build_incoming_call_twiml
from .deps import get_ctx

logger = logging.getLogger("onecall.voice")
router = APIRouter(tags=["voice"])


async def _raw_form(request: Request) -> dict[str, str]:
    form = await request.form()
    return {key: str(value) for key, value in form.items()}


async def _validated_form(request: Request, ctx: AppContext) -> dict[str, str]:
    """Parse a Twilio webhook body and validate ``X-Twilio-Signature`` when enabled."""
    params = await _raw_form(request)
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


def _parse_handoff(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _xml(content: str) -> Response:
    return Response(content=content, media_type="application/xml")


# ---------------------------------------------------------------------------
# Incoming call
# ---------------------------------------------------------------------------
@router.post("/twiml")
async def incoming_call(request: Request) -> Response:
    """Twilio Voice webhook. Returns TwiML that opens a Conversation Relay session."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    twiml = build_incoming_call_twiml(ctx.settings, from_number=params.get("From"))
    return _xml(twiml)


# ---------------------------------------------------------------------------
# Conversation Relay <Connect action>
# ---------------------------------------------------------------------------
@router.post("/twiml/connect-action")
async def connect_action(request: Request) -> Response:
    """Called when the Conversation Relay session ends.

    With ``HandoffData`` (emergency connection or directory call routing) the
    returned TwiML reroutes the caller's live call or bridges them into a
    conference while ONECALL dials the destination on their behalf.
    """
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)

    handoff = _parse_handoff(params.get("HandoffData"))
    if handoff is not None:
        twiml = await asyncio.to_thread(handoff_flow.execute_handoff, ctx, handoff, params)
        return _xml(twiml)

    call_sid = params.get("CallSid")
    if call_sid and params.get("SessionStatus") in ("ended", "completed", "failed"):
        with ctx.session() as db:
            call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()
            if call is not None and call.status == "in_progress":
                from ..timeutil import utcnow

                call.status = "completed"
                call.ended_at = utcnow()
    return _xml(build_connect_action_twiml())


# ---------------------------------------------------------------------------
# Handoff callbacks
# ---------------------------------------------------------------------------
@router.post("/twiml/dial-action")
async def dial_action(
    request: Request,
    kind: str = Query(..., pattern="^(emergency|route)$"),
    entity_id: str = Query(..., alias="id"),
    token: str = Query(...),
) -> Response:
    """Twilio reports here how the ``<Dial>`` / conference ended for the caller's leg."""
    ctx = get_ctx(request)
    params = await _validated_form(request, ctx)
    if not verify_action_token(ctx.settings.jwt_secret, kind, entity_id, token):
        raise HTTPException(status_code=403, detail="Invalid action token")
    twiml = await asyncio.to_thread(handoff_flow.finish_dial, ctx, kind, entity_id, params)
    return _xml(twiml)


@router.api_route("/twiml/responder", methods=["GET", "POST"])
async def responder(
    request: Request,
    kind: str = Query(..., pattern="^(emergency|route)$"),
    entity_id: str = Query(..., alias="id"),
    token: str = Query(...),
) -> Response:
    """TwiML fetched when the outbound responder leg is answered (token protected)."""
    ctx = get_ctx(request)
    if not verify_action_token(ctx.settings.jwt_secret, kind, entity_id, token):
        raise HTTPException(status_code=403, detail="Invalid responder token")
    twiml = await asyncio.to_thread(handoff_flow.responder_twiml, ctx, kind, entity_id)
    return _xml(twiml)


@router.post("/voice/connect-status")
async def connect_status(
    request: Request,
    kind: str = Query(..., pattern="^(emergency|route)$"),
    entity_id: str = Query(..., alias="id"),
    token: str = Query(...),
) -> Response:
    """Twilio status callback for the outbound responder leg (token protected)."""
    ctx = get_ctx(request)
    if not verify_action_token(ctx.settings.jwt_secret, kind, entity_id, token):
        raise HTTPException(status_code=403, detail="Invalid status token")
    params = await _raw_form(request)
    await asyncio.to_thread(
        handoff_flow.outbound_status, ctx, kind, entity_id, params.get("CallStatus", ""), params
    )
    return Response(status_code=204)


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
