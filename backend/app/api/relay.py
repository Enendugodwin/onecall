"""Conversation Relay WebSocket handler and dashboard live-events WebSocket."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..context import AppContext
from ..models import Call, Caller, Conversation, ConversationEvent, User
from ..security import AuthError, decode_access_token
from ..services.audit import record_audit
from ..timeutil import utcnow
from ..voice.signatures import validate_websocket_signature
from .deps import get_ctx

logger = logging.getLogger("onecall.relay")

router = APIRouter(tags=["voice"])


def _mask(phone: str) -> str:
    if not phone:
        return ""
    return "*" * max(0, len(phone) - 4) + phone[-4:]


# ---------------------------------------------------------------------------
# Synchronous DB work executed in worker threads
# ---------------------------------------------------------------------------
def setup_call(ctx: AppContext, data: dict) -> dict:
    call_sid = data.get("callSid") or f"CA-local-{uuid4().hex[:16]}"
    custom = data.get("customParameters") or {}
    from_number = data.get("from") or custom.get("callerNumber") or ""
    to_number = data.get("to") or ""
    with ctx.session() as db:
        call = db.execute(select(Call).where(Call.twilio_call_sid == call_sid)).scalars().first()
        if call is not None and call.conversation_id:
            conversation = db.get(Conversation, call.conversation_id)
            if conversation is not None:
                call.status = "in_progress"
                call.ended_at = None
                return {"conversation_id": conversation.id, "call_id": call.id, "reconnected": True}
        caller = None
        if from_number:
            caller = db.execute(select(Caller).where(Caller.phone == from_number)).scalars().first()
        if caller is None:
            caller = Caller(phone=from_number or f"unknown:{call_sid[:24]}")
            db.add(caller)
            db.flush()
        if call is None:
            call = Call(
                twilio_call_sid=call_sid,
                from_number=from_number,
                to_number=to_number,
                direction=data.get("direction") or "inbound",
                status="in_progress",
            )
            db.add(call)
            db.flush()
        else:
            call.status = "in_progress"
        conversation = Conversation(
            call_id=call.id,
            state={
                "caller_id": caller.id,
                "caller_phone": caller.phone,
                "twilio_session_id": data.get("sessionId"),
                "connection_type": data.get("connectionType", "initial"),
            },
        )
        db.add(conversation)
        db.flush()
        call.conversation_id = conversation.id
        record_audit(
            db,
            actor_type="system",
            actor_id="twilio",
            action="call_started",
            resource_type="call",
            resource_id=call.id,
            details={"conversation_id": conversation.id, "reconnected": False},
        )
        info = {"conversation_id": conversation.id, "call_id": call.id, "reconnected": False}
    ctx.emit({"type": "call.started", "call_id": call.id, "conversation_id": conversation.id, "from_masked": _mask(from_number)})
    return info


def run_turn(ctx: AppContext, conversation_id: str, text: str) -> tuple[str, dict | None]:
    """Run one caller turn. Returns ``(reply, pending_handoff)``.

    ``pending_handoff`` is set when the agent requested a live connection
    (emergency services or a directory call route). The relay sends the reply
    text first, then ends the Conversation Relay session with ``handoffData`` so
    Twilio can execute the TwiML returned by ``/twiml/connect-action``.
    """
    with ctx.session() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return "Sorry, I lost the call context. Could you repeat that?", None
        call = db.get(Call, conversation.call_id)
        state = conversation.state or {}
        caller = db.get(Caller, state.get("caller_id")) if state.get("caller_id") else None
        if caller is None:
            caller = db.execute(select(Caller).where(Caller.phone == call.from_number)).scalars().first()
        if caller is None:
            caller = Caller(phone=call.from_number or "unknown")
            db.add(caller)
            db.flush()
        reply = ctx.orchestrator.handle_turn(db, conversation=conversation, call=call, caller=caller, text=text)
        final_state = dict(conversation.state or {})
        handoff = final_state.pop("pending_handoff", None)
        if handoff is not None:
            # Clear it so the handoff can never fire twice for the same call.
            conversation.state = final_state
            db.flush()
        return reply, handoff if isinstance(handoff, dict) else None


def end_call(ctx: AppContext, conversation_id: str) -> None:
    with ctx.session() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return
        call = db.get(Call, conversation.call_id)
        if call is None:
            return
        if call.status == "in_progress":
            call.status = "completed"
            call.ended_at = utcnow()
            record_audit(
                db,
                actor_type="system",
                actor_id="twilio",
                action="call_ended",
                resource_type="call",
                resource_id=call.id,
                details={"conversation_id": conversation.id},
            )
            call_id = call.id
        else:
            call_id = call.id
    ctx.emit({"type": "call.ended", "call_id": call_id, "conversation_id": conversation_id})


def record_interrupt(ctx: AppContext, conversation_id: str, data: dict) -> None:
    with ctx.session() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            return
        db.add(
            ConversationEvent(
                conversation_id=conversation_id,
                role="system",
                text="caller_interrupted",
                meta={
                    "utteranceUntilInterrupt": data.get("utteranceUntilInterrupt", "")[:300],
                    "durationUntilInterruptMs": data.get("durationUntilInterruptMs"),
                },
            )
        )


# ---------------------------------------------------------------------------
# Conversation Relay WebSocket
# ---------------------------------------------------------------------------
def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
    return parts or ["Sorry, could you say that again?"]


async def _process_and_send(
    websocket: WebSocket,
    ctx: AppContext,
    conversation_id: str,
    text: str,
    send_lock: asyncio.Lock,
) -> None:
    try:
        reply, handoff = await asyncio.to_thread(run_turn, ctx, conversation_id, text)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Turn processing failed")
        reply, handoff = "Sorry, I had trouble with that. Could you say that again?", None
    chunks = _split_sentences(reply)
    async with send_lock:
        for index, chunk in enumerate(chunks):
            is_last = index == len(chunks) - 1
            try:
                await websocket.send_json(
                    {
                        "type": "text",
                        "token": chunk + ("" if is_last else " "),
                        "last": is_last,
                        "interruptible": True,
                        "preemptible": True,
                    }
                )
            except Exception:
                return
        if handoff is not None:
            # End the Conversation Relay session and hand control back to
            # Twilio. Twilio then requests /twiml/connect-action with
            # HandoffData, where the live connection TwiML is served.
            try:
                await websocket.send_json(
                    {"type": "end", "handoffData": json.dumps(handoff, separators=(",", ":"))}
                )
                logger.info(
                    "relay handoff conversation=%s kind=%s",
                    conversation_id,
                    handoff.get("kind") or "emergency",
                )
            except Exception:
                logger.exception("Failed to send handoff end message")


@router.websocket("/ws/relay")
async def relay_websocket(websocket: WebSocket) -> None:
    ctx: AppContext = get_ctx(websocket)  # type: ignore[arg-type]
    settings = ctx.settings

    if settings.signature_validation_active:
        signature = websocket.headers.get("x-twilio-signature")
        ws_origin = (
            settings.public_origin.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        )
        url = ws_origin + websocket.url.path
        if websocket.url.query:
            url += "?" + websocket.url.query
        if not validate_websocket_signature(
            auth_token=settings.twilio_auth_token, url=url, signature=signature
        ):
            await websocket.close(code=4401)
            return

    await websocket.accept()
    conversation_id: str | None = None
    partial = ""
    current_task: asyncio.Task | None = None
    send_lock = asyncio.Lock()

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            message_type = data.get("type")

            if message_type == "setup":
                try:
                    info = await asyncio.to_thread(setup_call, ctx, data)
                except Exception:
                    logger.exception("Relay setup failed")
                    await websocket.close(code=1011)
                    return
                conversation_id = info["conversation_id"]
            elif message_type == "prompt":
                fragment = data.get("voicePrompt") or ""
                if data.get("last"):
                    text = (partial + " " + fragment).strip()
                    partial = ""
                    if text and conversation_id:
                        if current_task is not None and not current_task.done():
                            current_task.cancel()
                        current_task = asyncio.create_task(
                            _process_and_send(websocket, ctx, conversation_id, text, send_lock)
                        )
                else:
                    partial = (partial + " " + fragment).strip()
            elif message_type == "interrupt":
                if current_task is not None and not current_task.done():
                    current_task.cancel()
                if conversation_id:
                    try:
                        await asyncio.to_thread(record_interrupt, ctx, conversation_id, data)
                    except Exception:  # pragma: no cover
                        logger.exception("Failed to record interrupt")
            elif message_type == "dtmf":
                digit = str(data.get("digit") or "")
                mapped = {"1": "yes", "2": "no"}.get(digit, digit)
                if mapped and conversation_id:
                    if current_task is not None and not current_task.done():
                        current_task.cancel()
                    current_task = asyncio.create_task(
                        _process_and_send(websocket, ctx, conversation_id, mapped, send_lock)
                    )
            elif message_type == "error":
                logger.warning("Conversation Relay reported an error: %s", data.get("description"))
            # "info" messages are informational only.
    except WebSocketDisconnect:
        pass
    finally:
        if current_task is not None and not current_task.done():
            current_task.cancel()
        if conversation_id:
            try:
                await asyncio.to_thread(end_call, ctx, conversation_id)
            except Exception:  # pragma: no cover
                logger.exception("Failed to mark call ended")


# ---------------------------------------------------------------------------
# Live dashboard events WebSocket (ops/admin and authenticated providers)
# ---------------------------------------------------------------------------
@router.websocket("/ws/events")
async def events_websocket(websocket: WebSocket) -> None:
    ctx: AppContext = get_ctx(websocket)  # type: ignore[arg-type]
    token = websocket.query_params.get("token", "")
    payload: dict = {}
    user: User | None = None
    try:
        if token:
            payload = decode_access_token(
                token, secret=ctx.settings.jwt_secret, algorithm=ctx.settings.jwt_algorithm
            )
            with ctx.session() as db:
                user = db.get(User, payload.get("sub"))
    except (AuthError, Exception):
        user = None
    if user is None or not user.is_active or user.role not in ("admin", "operations", "provider"):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    queue = ctx.hub.subscribe()
    ctx.hub.bind_loop(queue)
    role = user.role
    provider_filter = user.provider_id if role == "provider" else None
    try:
        await websocket.send_json({"type": "hello", "role": role})
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
                continue
            if role == "provider":
                if not provider_filter or event.get("provider_id") != provider_filter:
                    continue
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    except Exception:  # pragma: no cover
        logger.exception("Events websocket error")
    finally:
        ctx.hub.unsubscribe(queue)
