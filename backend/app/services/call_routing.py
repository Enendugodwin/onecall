"""Contact directory and live call routing (transfer or outbound bridge).

A caller can ask ONECALL to be connected to a business / customer-support line
from the directory (for example "I need to talk to GTBank customer support").
The same handoff mechanism used for emergency connections is reused:

``simulated`` → no external call; the agent gives the directory number instead.
``transfer``  → the caller's live call leg is rerouted to the directory entry.
``bridge``    → ONECALL calls the directory entry and joins both in a conference.

Status values share the emergency connection vocabulary
(``requested → dialing → connected → completed | failed | cancelled``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..enums import CONNECT_STATUS_LABELS, CONNECT_TERMINAL_STATUSES, EmergencyConnectStatus
from ..models import CallRoute, DirectoryContact
from ..timeutil import isoformat_utc, utcnow
from .dispatch import record_dispatch_event
from .emergency_connect import mask_destination

E164_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _contains(normalized: str, phrase: str) -> bool:
    phrase = _normalize(phrase)
    if not phrase:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", normalized) is not None


def valid_phone_numbers(numbers: list[str]) -> bool:
    return bool(numbers) and all(
        isinstance(n, str) and E164_PATTERN.match(n.strip()) for n in numbers
    )


# ---------------------------------------------------------------------------
# Directory lookup
# ---------------------------------------------------------------------------
def score_contact(contact: DirectoryContact, text: str) -> int:
    normalized = _normalize(text)
    score = 0
    for alias in contact.aliases or []:
        if _contains(normalized, str(alias)):
            score += max(2, len(_normalize(str(alias)).split()) * 2)
    if contact.display_name and _contains(normalized, contact.display_name):
        score += 6
    if contact.organization and _contains(normalized, contact.organization):
        score += 4
    return score


def serialize_contact(contact: DirectoryContact) -> dict[str, Any]:
    numbers = [str(n) for n in (contact.phone_numbers or [])]
    return {
        "id": contact.id,
        "display_name": contact.display_name,
        "organization": contact.organization,
        "department": contact.department,
        "category": contact.category,
        "description": contact.description,
        "aliases": list(contact.aliases or []),
        "phone_numbers": numbers,
        "country": contact.country,
        "is_demo": contact.is_demo,
        "active": contact.active,
        "is_routable": bool(contact.active and numbers),
    }


def find_contacts(
    db: Session, query: str, *, limit: int = 3, active_only: bool = True
) -> list[dict[str, Any]]:
    normalized = _normalize(query)
    if not normalized:
        return []
    statement = select(DirectoryContact)
    if active_only:
        statement = statement.where(DirectoryContact.active.is_(True))
    scored: list[tuple[int, DirectoryContact]] = []
    for contact in db.execute(statement).scalars().all():
        score = score_contact(contact, normalized)
        if score > 0:
            scored.append((score, contact))
    scored.sort(key=lambda item: (-item[0], item[1].display_name))
    results: list[dict[str, Any]] = []
    for score, contact in scored[:limit]:
        data = serialize_contact(contact)
        data["score"] = score
        results.append(data)
    return results


# ---------------------------------------------------------------------------
# Routing state machine
# ---------------------------------------------------------------------------
def _emit_update(emit: Callable[[dict[str, Any]], None] | None, route: CallRoute) -> None:
    if emit is None:
        return
    try:
        emit(
            {
                "type": "route.updated",
                "route_id": route.id,
                "status": route.status,
                "mode": route.mode,
            }
        )
    except Exception:  # pragma: no cover
        pass


def _event(
    db: Session,
    route: CallRoute,
    event_type: str,
    message: str,
    payload: dict[str, Any],
    *,
    actor: str,
    emit: Callable[[dict[str, Any]], None] | None,
) -> None:
    record_dispatch_event(
        db,
        event_type=event_type,
        call_route_id=route.id,
        actor=actor,
        message=message,
        payload=payload,
        emit=emit,
    )


def request_route(
    db: Session,
    *,
    contact: DirectoryContact,
    call,
    conversation,
    caller,
    settings,
    actor: str = "agent",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Decide whether the call can be routed live and record the request."""
    mode = settings.resolved_call_routing_mode
    label = contact.display_name
    numbers = [str(n) for n in (contact.phone_numbers or []) if isinstance(n, str) and n]

    if mode == "simulated" or not numbers:
        return {
            "requested": False,
            "mode": "simulated",
            "status": "simulated",
            "label": label,
            "phone_numbers": numbers[:1],
            "connected": False,
            "note": "Simulated routing only; no call was transferred.",
        }

    # Idempotent: reuse an in-flight route for this conversation.
    if conversation is not None:
        existing = db.execute(
            select(CallRoute)
            .where(
                CallRoute.conversation_id == conversation.id,
                CallRoute.status.in_(
                    (EmergencyConnectStatus.REQUESTED, EmergencyConnectStatus.DIALING)
                ),
            )
        ).scalars().first()
        if existing is not None:
            return {
                "requested": True,
                "mode": existing.mode,
                "status": existing.status,
                "label": existing.label,
                "route_id": existing.id,
                "connected": False,
            }

    route = CallRoute(
        call_id=getattr(call, "id", None),
        conversation_id=getattr(conversation, "id", None),
        caller_id=getattr(caller, "id", None),
        caller_phone=getattr(caller, "phone", "") or "",
        contact_id=contact.id,
        label=label,
        destinations=numbers,
        destination=numbers[0],
        mode=mode,
        status=EmergencyConnectStatus.REQUESTED,
    )
    db.add(route)
    db.flush()
    _event(
        db,
        route,
        "call_route_requested",
        f"Call routing requested ({mode}) to {label}",
        {
            "route_id": route.id,
            "contact_id": contact.id,
            "label": label,
            "mode": mode,
            "destination_masked": mask_destination(numbers[0]),
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()
    return {
        "requested": True,
        "mode": mode,
        "status": "requested",
        "label": label,
        "route_id": route.id,
        "connected": False,
    }


def mark_route_transfer_dialing(
    db: Session,
    route: CallRoute,
    *,
    destination: str,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    route.status = EmergencyConnectStatus.DIALING
    route.destination = destination or route.destination
    route.updated_at = utcnow()
    _event(
        db,
        route,
        "call_route_dialing",
        f"Rerouting the caller to {route.label}",
        {"route_id": route.id, "mode": route.mode, "destination_masked": mask_destination(route.destination)},
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()


def mark_route_outbound_started(
    db: Session,
    route: CallRoute,
    *,
    destination: str,
    outbound_call_sid: str,
    caller_call_sid: str | None,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    route.status = EmergencyConnectStatus.DIALING
    route.destination = destination
    route.outbound_call_sid = outbound_call_sid
    route.caller_call_sid = caller_call_sid
    route.updated_at = utcnow()
    _event(
        db,
        route,
        "call_route_outbound_started",
        f"ONECALL is calling {route.label} on the caller's behalf; caller is waiting in a conference bridge",
        {
            "route_id": route.id,
            "mode": route.mode,
            "destination_masked": mask_destination(destination),
            "outbound_call_sid": outbound_call_sid,
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()


def mark_route_connected(
    db: Session,
    route: CallRoute,
    *,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if route.status in CONNECT_TERMINAL_STATUSES or route.status == EmergencyConnectStatus.CONNECTED:
        return False
    route.status = EmergencyConnectStatus.CONNECTED
    route.connected_at = utcnow()
    route.updated_at = utcnow()
    _event(
        db,
        route,
        "call_route_connected",
        f"{route.label} answered; the caller and the destination are connected",
        {"route_id": route.id, "mode": route.mode, "destination_masked": mask_destination(route.destination)},
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()
    return True


def mark_route_completed(
    db: Session,
    route: CallRoute,
    *,
    duration_seconds: int | None = None,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if route.status in CONNECT_TERMINAL_STATUSES:
        return False
    route.status = EmergencyConnectStatus.COMPLETED
    route.updated_at = utcnow()
    route.ended_at = utcnow()
    payload: dict[str, Any] = {
        "route_id": route.id,
        "mode": route.mode,
        "destination_masked": mask_destination(route.destination),
        "answered": route.connected_at is not None,
    }
    if duration_seconds is not None:
        payload["duration_seconds"] = duration_seconds
    _event(db, route, "call_route_completed", f"The routed call to {route.label} ended", payload, actor=actor, emit=emit)
    _emit_update(emit, route)
    db.flush()
    return True


def mark_route_failed(
    db: Session,
    route: CallRoute,
    *,
    reason: str = "destination unreachable",
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if route.status in CONNECT_TERMINAL_STATUSES:
        return False
    route.status = EmergencyConnectStatus.FAILED
    route.updated_at = utcnow()
    route.ended_at = utcnow()
    _event(
        db,
        route,
        "call_route_failed",
        f"Could not connect the caller to {route.label}: {reason}",
        {"route_id": route.id, "mode": route.mode, "destination_masked": mask_destination(route.destination), "reason": reason},
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()
    return True


def mark_route_cancelled(
    db: Session,
    route: CallRoute,
    *,
    reason: str = "the caller ended the call before the connection completed",
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if route.status in CONNECT_TERMINAL_STATUSES:
        return False
    route.status = EmergencyConnectStatus.CANCELLED
    route.updated_at = utcnow()
    route.ended_at = utcnow()
    _event(
        db,
        route,
        "call_route_cancelled",
        f"Call routing to {route.label} cancelled: {reason}",
        {"route_id": route.id, "mode": route.mode, "destination_masked": mask_destination(route.destination)},
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, route)
    db.flush()
    return True


def _mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    if len(phone) <= 4:
        return "****"
    return "*" * (len(phone) - 4) + phone[-4:]


def serialize_route(route: CallRoute) -> dict[str, Any]:
    return {
        "id": route.id,
        "label": route.label,
        "contact_id": route.contact_id,
        "mode": route.mode,
        "status": route.status,
        "status_label": CONNECT_STATUS_LABELS.get(route.status, route.status),
        "destination_masked": mask_destination(route.destination),
        "caller_phone_masked": _mask_phone(route.caller_phone),
        "call_id": route.call_id,
        "conversation_id": route.conversation_id,
        "connected_at": isoformat_utc(route.connected_at),
        "ended_at": isoformat_utc(route.ended_at),
        "created_at": isoformat_utc(route.created_at),
        "updated_at": isoformat_utc(route.updated_at),
    }
