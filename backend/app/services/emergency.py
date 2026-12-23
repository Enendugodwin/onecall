"""Emergency incident workflow (simulated escalation, clearly labelled).

ONECALL never claims that an ambulance, police or rescue team has been
dispatched. Emergency incidents are recorded, surfaced to operators in the
dashboard, and marked ``simulated=True`` unless a real, authorised integration
is added in future.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..enums import (
    CONNECT_MODE_LABELS,
    CONNECT_STATUS_LABELS,
    EMERGENCY_SIMULATION_NOTICE,
    EmergencyConnectMode,
    EmergencyConnectStatus,
    EscalationStatus,
    IncidentStatus,
)
from ..models import EmergencyIncident
from ..timeutil import isoformat_utc, utcnow
from .audit import record_audit
from .dispatch import DispatchError, record_dispatch_event


def create_emergency_incident(
    db: Session,
    *,
    kind: str,
    description: str,
    caller_phone: str = "",
    call_id: str | None = None,
    conversation_id: str | None = None,
    caller_id: str | None = None,
    location_text: str = "",
    lat: float | None = None,
    lon: float | None = None,
    guidance: list[str] | None = None,
    simulated: bool | None = None,
    connect_mode: str = EmergencyConnectMode.SIMULATED,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> EmergencyIncident:
    now = utcnow()
    mode = str(connect_mode or EmergencyConnectMode.SIMULATED)
    if mode not in (
        EmergencyConnectMode.TRANSFER,
        EmergencyConnectMode.BRIDGE,
        EmergencyConnectMode.SIMULATED,
    ):
        mode = EmergencyConnectMode.SIMULATED
    # Simulated unless a live mode was explicitly selected.
    is_simulated = (mode == EmergencyConnectMode.SIMULATED) if simulated is None else bool(simulated)
    initial_connect_status = (
        EmergencyConnectStatus.SIMULATED
        if is_simulated
        else EmergencyConnectStatus.PENDING
    )
    incident = EmergencyIncident(
        call_id=call_id,
        conversation_id=conversation_id,
        caller_id=caller_id,
        caller_phone=caller_phone,
        kind=kind,
        description=description,
        location_text=location_text,
        lat=lat,
        lon=lon,
        status=IncidentStatus.OPEN,
        escalation_status=EscalationStatus.SIMULATED_QUEUED,
        simulated=is_simulated,
        guidance=list(guidance or []),
        connect_mode=mode,
        connect_status=str(initial_connect_status),
        connect_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(incident)
    db.flush()
    record_dispatch_event(
        db,
        event_type="emergency_incident_created",
        emergency_incident_id=incident.id,
        actor="agent",
        message=(
            f"Emergency incident created ({kind}); "
            + (
                "simulated escalation queued"
                if is_simulated
                else f"live emergency connection mode: {mode}"
            )
        ),
        payload={
            "kind": kind,
            "simulated": is_simulated,
            "connect_mode": mode,
            "connect_status": str(initial_connect_status),
            "location_text": location_text,
            "guidance": list(guidance or []),
            "notice": EMERGENCY_SIMULATION_NOTICE if is_simulated else "",
        },
        emit=emit,
    )
    record_audit(
        db,
        actor_type="agent",
        actor_id=conversation_id,
        action="emergency_incident_created",
        resource_type="emergency_incident",
        resource_id=incident.id,
        details={"kind": kind, "simulated": is_simulated, "connect_mode": mode},
    )
    db.flush()
    return incident


def update_incident_location(
    db: Session,
    incident: EmergencyIncident,
    *,
    location_text: str,
    lat: float | None,
    lon: float | None,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> EmergencyIncident:
    incident.location_text = location_text
    incident.lat = lat
    incident.lon = lon
    incident.updated_at = utcnow()
    record_dispatch_event(
        db,
        event_type="emergency_location_captured",
        emergency_incident_id=incident.id,
        actor="agent",
        message=f"Caller location captured: {location_text}",
        payload={"location_text": location_text, "lat": lat, "lon": lon},
        emit=emit,
    )
    db.flush()
    return incident


def acknowledge_incident(
    db: Session,
    incident_id: str,
    *,
    actor: str,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> EmergencyIncident:
    incident = db.get(EmergencyIncident, incident_id)
    if incident is None:
        raise DispatchError("incident_not_found", "Incident not found", 404)
    if incident.status == IncidentStatus.CLOSED:
        raise DispatchError("incident_closed", "Incident is already closed", 409)
    incident.status = IncidentStatus.ACKNOWLEDGED
    incident.escalation_status = EscalationStatus.OPERATOR_ACKNOWLEDGED
    incident.acknowledged_by = actor
    incident.updated_at = utcnow()
    record_dispatch_event(
        db,
        event_type="emergency_acknowledged_by_operator",
        emergency_incident_id=incident.id,
        actor=f"operator:{actor}",
        message="Operator acknowledged the incident",
        payload={"acknowledged_by": actor, "simulated": incident.simulated},
        emit=emit,
    )
    db.flush()
    return incident


def close_incident(
    db: Session,
    incident_id: str,
    *,
    actor: str,
    note: str | None = None,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> EmergencyIncident:
    incident = db.get(EmergencyIncident, incident_id)
    if incident is None:
        raise DispatchError("incident_not_found", "Incident not found", 404)
    if incident.status == IncidentStatus.CLOSED:
        return incident
    incident.status = IncidentStatus.CLOSED
    incident.escalation_status = EscalationStatus.CLOSED
    incident.closed_at = utcnow()
    incident.updated_at = utcnow()
    record_dispatch_event(
        db,
        event_type="emergency_incident_closed",
        emergency_incident_id=incident.id,
        actor=f"operator:{actor}",
        message="Emergency incident closed" + (f": {note}" if note else ""),
        payload={"note": note, "simulated": incident.simulated},
        emit=emit,
    )
    db.flush()
    return incident


def serialize_incident(incident: EmergencyIncident) -> dict[str, Any]:
    return {
        "id": incident.id,
        "call_id": incident.call_id,
        "conversation_id": incident.conversation_id,
        "caller_phone_masked": (
            ("*" * max(0, len(incident.caller_phone) - 4)) + incident.caller_phone[-4:]
            if incident.caller_phone
            else ""
        ),
        "kind": incident.kind,
        "description": incident.description,
        "location_text": incident.location_text,
        "lat": incident.lat,
        "lon": incident.lon,
        "status": incident.status,
        "escalation_status": incident.escalation_status,
        "simulated": incident.simulated,
        "simulation_label": _simulation_label(incident),
        "connect_mode": incident.connect_mode,
        "connect_mode_label": CONNECT_MODE_LABELS.get(
            incident.connect_mode, incident.connect_mode
        ),
        "connect_status": incident.connect_status,
        "connect_status_label": CONNECT_STATUS_LABELS.get(
            incident.connect_status, incident.connect_status
        ),
        "connect_destination_masked": _mask(incident.connect_destination),
        "connected_at": isoformat_utc(incident.connected_at),
        "connect_updated_at": isoformat_utc(incident.connect_updated_at),
        "guidance": incident.guidance or [],
        "acknowledged_by": incident.acknowledged_by,
        "created_at": isoformat_utc(incident.created_at),
        "updated_at": isoformat_utc(incident.updated_at),
        "closed_at": isoformat_utc(incident.closed_at),
    }


def _simulation_label(incident: EmergencyIncident) -> str:
    if incident.simulated:
        return "SIMULATED ESCALATION"
    mode = CONNECT_MODE_LABELS.get(incident.connect_mode, incident.connect_mode).upper()
    status = CONNECT_STATUS_LABELS.get(incident.connect_status, incident.connect_status).upper()
    return f"{mode} · {status}"


def _mask(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return "*" * (len(value) - 4) + value[-4:]


def list_incidents(db: Session, *, status: str | None = None, limit: int = 100) -> list[EmergencyIncident]:
    statement = select(EmergencyIncident).order_by(EmergencyIncident.created_at.desc()).limit(limit)
    if status:
        statement = statement.where(EmergencyIncident.status == status)
    return list(db.execute(statement).scalars().all())
