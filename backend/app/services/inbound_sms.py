"""Inbound SMS handling: callers text large information to ONECALL during a call.

Twilio posts inbound SMS to ``/twilio/sms``. We store the message, link it to
the caller's active (non-demo) call/conversation when one exists, and append a
``caller_sms`` conversation event so the assistant sees the text in the live
call history on its next turn. The agent can also pull messages explicitly via
the ``get_caller_messages`` tool.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Call, Caller, Conversation, ConversationEvent, SmsMessage
from ..timeutil import isoformat_utc, utcnow
from .audit import record_audit

MAX_EVENT_TEXT = 4000


def serialize_sms(message: SmsMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "from_number": message.from_number,
        "to_number": message.to_number,
        "body": message.body,
        "provider_message_sid": message.provider_message_sid,
        "call_id": message.call_id,
        "conversation_id": message.conversation_id,
        "linked_to_call": bool(message.conversation_id),
        "media_count": message.media_count,
        "received_at": isoformat_utc(message.created_at),
    }


def find_active_call(db: Session, from_number: str, *, allow_demo: bool = False) -> Call | None:
    """Most recent in-progress call from this number.

    Real inbound SMS never link to synthetic demo calls unless ``allow_demo`` is
    set (used only by guided Demo Mode scenarios).
    """
    if not from_number:
        return None
    statement = select(Call).where(
        Call.from_number == from_number,
        Call.status == "in_progress",
    )
    if not allow_demo:
        statement = statement.where(Call.direction != "demo")
    return db.execute(statement.order_by(Call.started_at.desc())).scalars().first()


def record_inbound_sms(
    db: Session,
    *,
    from_number: str,
    to_number: str = "",
    body: str = "",
    provider_message_sid: str | None = None,
    media_count: int = 0,
    allow_demo: bool = False,
) -> dict[str, Any]:
    """Store an inbound SMS (idempotent by provider MessageSid) and link it to the caller's call."""
    from_number = (from_number or "").strip()
    body = (body or "").strip()

    if provider_message_sid:
        existing = (
            db.execute(
                select(SmsMessage).where(SmsMessage.provider_message_sid == provider_message_sid)
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return {**serialize_sms(existing), "duplicate": True, "caller_created": False}

    caller = None
    caller_created = False
    if from_number:
        caller = db.execute(select(Caller).where(Caller.phone == from_number)).scalars().first()
        if caller is None:
            caller = Caller(phone=from_number)
            db.add(caller)
            db.flush()
            caller_created = True

    call = find_active_call(db, from_number, allow_demo=allow_demo)
    conversation_id: str | None = None
    if call is not None:
        if call.conversation_id and db.get(Conversation, call.conversation_id) is not None:
            conversation_id = call.conversation_id
        else:
            conversation = (
                db.execute(
                    select(Conversation)
                    .where(Conversation.call_id == call.id)
                    .order_by(Conversation.created_at.desc())
                )
                .scalars()
                .first()
            )
            if conversation is not None:
                conversation_id = conversation.id
                call.conversation_id = conversation.id

    message = SmsMessage(
        from_number=from_number,
        to_number=(to_number or "").strip(),
        body=body,
        provider_message_sid=provider_message_sid,
        call_id=call.id if call is not None else None,
        conversation_id=conversation_id,
        media_count=max(0, int(media_count or 0)),
    )
    db.add(message)
    db.flush()

    if conversation_id is not None:
        event_text = body[:MAX_EVENT_TEXT] if body else "(caller sent an SMS with no text — media only)"
        db.add(
            ConversationEvent(
                conversation_id=conversation_id,
                role="caller_sms",
                text=event_text,
                meta={
                    "sms_id": message.id,
                    "call_id": call.id if call is not None else None,
                    "media_count": message.media_count,
                },
            )
        )
        db.flush()

    record_audit(
        db,
        actor_type="caller",
        actor_id=caller.id if caller is not None else None,
        action="sms_received",
        resource_type="sms_message",
        resource_id=message.id,
        details={
            "linked_to_call": bool(conversation_id),
            "call_id": call.id if call is not None else None,
            "media_count": message.media_count,
            "chars": len(body),
        },
    )
    return {**serialize_sms(message), "duplicate": False, "caller_created": caller_created}


def list_recent_sms(db: Session, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = (
        db.execute(select(SmsMessage).order_by(SmsMessage.created_at.desc()).limit(limit))
        .scalars()
        .all()
    )
    return [serialize_sms(row) for row in rows]
