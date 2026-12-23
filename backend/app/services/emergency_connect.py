"""Live emergency connection state machine.

``simulated`` → incident is demo-only; nobody outside ONECALL is contacted.
``pending``   → live mode incident created, waiting for the caller's location.
``requested`` → the voice agent asked to connect the caller.
``dialing``   → transfer dial started / outbound responder call is ringing.
``connected`` → the responder answered and is bridged with the caller.
``completed`` / ``failed`` / ``cancelled`` → terminal outcomes.

Every transition is recorded as an immutable ``dispatch_events`` row.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from ..enums import (
    CONNECT_STATUS_LABELS,
    CONNECT_TERMINAL_STATUSES,
    EmergencyConnectMode,
    EmergencyConnectStatus,
)
from ..models import EmergencyIncident
from ..timeutil import utcnow
from .dispatch import record_dispatch_event


def mask_destination(number: str | None) -> str:
    if not number:
        return ""
    if len(number) <= 4:
        return "****"
    return "*" * (len(number) - 4) + number[-4:]


def action_token(secret: str, scope: str, entity_id: str) -> str:
    """Short HMAC token protecting responder TwiML / status / dial-action URLs.

    ``scope`` separates emergency incidents from directory call routes so a token
    minted for one entity can never be replayed against the other.
    """
    message = f"onecall-{scope}:{entity_id}".encode()
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()[:40]


def verify_action_token(secret: str, scope: str, entity_id: str, token: str) -> bool:
    if not secret or not token or not entity_id or not scope:
        return False
    return hmac.compare_digest(action_token(secret, scope, entity_id), token)


def emergency_action_token(secret: str, incident_id: str) -> str:
    """Token for the emergency-incident endpoints."""
    return action_token(secret, "emergency", incident_id)


def verify_emergency_token(secret: str, incident_id: str, token: str) -> bool:
    return verify_action_token(secret, "emergency", incident_id, token)


def _emit_update(emit: Callable[[dict[str, Any]], None] | None, incident: EmergencyIncident) -> None:
    if emit is None:
        return
    try:
        emit(
            {
                "type": "emergency.connect_updated",
                "incident_id": incident.id,
                "connect_mode": incident.connect_mode,
                "connect_status": incident.connect_status,
            }
        )
    except Exception:  # pragma: no cover - live updates must never break the call
        pass


def _event(
    db: Session,
    incident: EmergencyIncident,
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
        emergency_incident_id=incident.id,
        actor=actor,
        message=message,
        payload=payload,
        emit=emit,
    )


def request_connect(
    db: Session,
    incident: EmergencyIncident,
    *,
    settings,
    actor: str = "agent",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Decide whether this incident can be connected live and record the request.

    Returns a dictionary the voice agent uses to phrase its reply. It never
    claims the caller is connected yet — only that the handoff was requested.
    """
    mode = settings.resolved_emergency_connect_mode
    label = settings.emergency_destination_label or "emergency services"

    if mode == EmergencyConnectMode.SIMULATED or not settings.emergency_destinations:
        incident.connect_mode = EmergencyConnectMode.SIMULATED
        incident.connect_status = EmergencyConnectStatus.SIMULATED
        incident.simulated = True
        incident.connect_updated_at = utcnow()
        db.flush()
        return {
            "requested": False,
            "mode": "simulated",
            "status": "simulated",
            "label": "emergency services",
            "connected": False,
            "note": "Simulated escalation only; no external call was placed.",
        }

    # Idempotent: never schedule a second handoff for the same incident.
    if incident.connect_status in (
        EmergencyConnectStatus.REQUESTED,
        EmergencyConnectStatus.DIALING,
    ):
        return {
            "requested": True,
            "mode": incident.connect_mode,
            "status": incident.connect_status,
            "label": label,
            "connected": False,
        }
    if incident.connect_status in (
        EmergencyConnectStatus.CONNECTED,
        EmergencyConnectStatus.COMPLETED,
    ):
        return {
            "requested": False,
            "mode": incident.connect_mode,
            "status": incident.connect_status,
            "label": label,
            "connected": True,
        }

    destinations = settings.emergency_destinations
    incident.connect_mode = mode
    incident.connect_status = EmergencyConnectStatus.REQUESTED
    incident.simulated = False
    incident.connect_destination = destinations[0]
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_requested"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_connect_requested",
        f"Live emergency connection requested ({mode}) to {label}",
        {
            "incident_id": incident.id,
            "mode": mode,
            "label": label,
            "destination_masked": mask_destination(destinations[0]),
            "destination_count": len(destinations),
            "simulated": False,
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()
    return {
        "requested": True,
        "mode": mode,
        "status": "requested",
        "label": label,
        "connected": False,
    }


def mark_transfer_dialing(
    db: Session,
    incident: EmergencyIncident,
    *,
    destination: str,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """The caller's live leg is being rerouted to ``destination`` via TwiML ``<Dial>``."""
    incident.connect_status = EmergencyConnectStatus.DIALING
    incident.connect_destination = destination or incident.connect_destination
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_dialing"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_transfer_started",
        "Rerouting the caller's call to the emergency destination",
        {
            "incident_id": incident.id,
            "mode": incident.connect_mode,
            "destination_masked": mask_destination(incident.connect_destination),
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()


def mark_outbound_started(
    db: Session,
    incident: EmergencyIncident,
    *,
    destination: str,
    outbound_call_sid: str,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """ONECALL placed an outbound call to the destination on the caller's behalf."""
    incident.connect_status = EmergencyConnectStatus.DIALING
    incident.connect_destination = destination
    incident.connect_call_sid = outbound_call_sid
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_dialing"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_outbound_call_started",
        "ONECALL is calling the emergency destination on the caller's behalf; caller is waiting in a conference bridge",
        {
            "incident_id": incident.id,
            "mode": incident.connect_mode,
            "destination_masked": mask_destination(destination),
            "outbound_call_sid": outbound_call_sid,
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()


def mark_connected(
    db: Session,
    incident: EmergencyIncident,
    *,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if incident.connect_status in CONNECT_TERMINAL_STATUSES:
        return False
    if incident.connect_status == EmergencyConnectStatus.CONNECTED:
        return False
    incident.connect_status = EmergencyConnectStatus.CONNECTED
    incident.connected_at = utcnow()
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connected"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_connect_connected",
        "The emergency destination answered; caller and responder are connected",
        {
            "incident_id": incident.id,
            "mode": incident.connect_mode,
            "destination_masked": mask_destination(incident.connect_destination),
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()
    return True


def mark_completed(
    db: Session,
    incident: EmergencyIncident,
    *,
    duration_seconds: int | None = None,
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if incident.connect_status in (
        EmergencyConnectStatus.COMPLETED,
        EmergencyConnectStatus.FAILED,
        EmergencyConnectStatus.CANCELLED,
    ):
        return False
    incident.connect_status = EmergencyConnectStatus.COMPLETED
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_completed"
    incident.updated_at = utcnow()
    payload: dict[str, Any] = {
        "incident_id": incident.id,
        "mode": incident.connect_mode,
        "destination_masked": mask_destination(incident.connect_destination),
        "responder_answered": incident.connected_at is not None,
    }
    if duration_seconds is not None:
        payload["duration_seconds"] = duration_seconds
    _event(
        db,
        incident,
        "emergency_connect_completed",
        "The live emergency call ended",
        payload,
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()
    return True


def mark_failed(
    db: Session,
    incident: EmergencyIncident,
    *,
    reason: str = "destination unreachable",
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if incident.connect_status in CONNECT_TERMINAL_STATUSES:
        return False
    incident.connect_status = EmergencyConnectStatus.FAILED
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_failed"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_connect_failed",
        f"Live emergency connection failed: {reason}",
        {
            "incident_id": incident.id,
            "mode": incident.connect_mode,
            "destination_masked": mask_destination(incident.connect_destination),
            "reason": reason,
            "status_label": CONNECT_STATUS_LABELS[EmergencyConnectStatus.FAILED],
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()
    return True


def mark_cancelled(
    db: Session,
    incident: EmergencyIncident,
    *,
    reason: str = "the caller ended the call before the connection completed",
    actor: str = "system",
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    if incident.connect_status in CONNECT_TERMINAL_STATUSES:
        return False
    incident.connect_status = EmergencyConnectStatus.CANCELLED
    incident.connect_updated_at = utcnow()
    incident.escalation_status = "live_connection_cancelled"
    incident.updated_at = utcnow()
    _event(
        db,
        incident,
        "emergency_connect_cancelled",
        f"Live emergency connection cancelled: {reason}",
        {
            "incident_id": incident.id,
            "mode": incident.connect_mode,
            "destination_masked": mask_destination(incident.connect_destination),
        },
        actor=actor,
        emit=emit,
    )
    _emit_update(emit, incident)
    db.flush()
    return True
