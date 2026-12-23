"""Emergency workflow tests: deterministic detection, simulated escalation, honesty."""

from __future__ import annotations

from sqlalchemy import select

from app.enums import IncidentStatus
from app.models import DispatchEvent, EmergencyIncident, Provider
from app.services import emergency

from helpers import say, start_call, state_of


def test_medical_emergency_creates_simulated_incident_with_guidance(ctx):
    ids = start_call(ctx, phone="+234-800-555-0301")
    reply = say(ctx, ids, "My father is having difficulty breathing.")
    lowered = reply.lower()
    assert "112" in reply
    assert "simulated" in lowered
    assert "not contacted any emergency service" in lowered
    assert "ambulance" not in lowered
    assert "where are you" in lowered

    state = state_of(ctx, ids)
    assert state["flow"] == "emergency"
    assert state["emergency_incident_id"]
    with ctx.session() as db:
        incident = db.get(EmergencyIncident, state["emergency_incident_id"])
        assert incident.kind == "medical"
        assert incident.simulated is True
        assert incident.status == IncidentStatus.OPEN
        assert incident.escalation_status == "simulated_escalation_queued"
        assert incident.guidance and any("112" in line for line in incident.guidance)
        assert incident.location_text == ""
        escalations = db.execute(
            select(DispatchEvent).where(
                DispatchEvent.emergency_incident_id == incident.id,
                DispatchEvent.event_type == "escalated_to_human",
            )
        ).scalars().all()
        assert len(escalations) == 1


def test_emergency_follow_up_captures_location(ctx):
    ids = start_call(ctx, phone="+234-800-555-0302")
    say(ctx, ids, "Someone is not breathing.")
    reply = say(ctx, ids, "I'm in Yaba.")
    lowered = reply.lower()
    assert "yaba, lagos" in lowered
    assert "112" in reply
    assert "simulated" in lowered
    with ctx.session() as db:
        incident = db.get(EmergencyIncident, state_of(ctx, ids)["emergency_incident_id"])
        assert incident.location_text == "Yaba, Lagos"
        assert incident.lat is not None and incident.lon is not None
        event_types = [
            e.event_type
            for e in db.execute(
                select(DispatchEvent).where(DispatchEvent.emergency_incident_id == incident.id)
            ).scalars()
        ]
        assert "emergency_location_captured" in event_types

    # Unrecognised follow-up asks for the location again for a vague phrase.
    ids2 = start_call(ctx, phone="+234-800-555-0303")
    say(ctx, ids2, "The kitchen is on fire.")
    reply2 = say(ctx, ids2, "Please hurry.")
    assert "couldn't place" in reply2.lower() or "where are you" in reply2.lower()
    assert "112" in reply2


def test_emergency_flow_does_not_depend_on_providers(ctx):
    with ctx.session() as db:
        for provider in db.execute(select(Provider)).scalars().all():
            provider.availability = False
    ids = start_call(ctx, phone="+234-800-555-0304")
    reply = say(ctx, ids, "There's been a car accident on the expressway and someone is injured.")
    assert "112" in reply
    assert "simulated" in reply.lower()
    with ctx.session() as db:
        incident = db.get(EmergencyIncident, state_of(ctx, ids)["emergency_incident_id"])
        assert incident.kind == "accident"
        assert incident.simulated is True


def test_emergency_operator_acknowledge_and_close(ctx):
    ids = start_call(ctx, phone="+234-800-555-0305")
    say(ctx, ids, "My neighbor swallowed poison.")
    incident_id = state_of(ctx, ids)["emergency_incident_id"]
    with ctx.session() as db:
        incident = emergency.acknowledge_incident(db, incident_id, actor="ops@onecall.demo", emit=ctx.emit)
        assert incident.status == IncidentStatus.ACKNOWLEDGED
        assert incident.acknowledged_by == "ops@onecall.demo"
        assert incident.escalation_status == "operator_acknowledged"
        incident = emergency.close_incident(db, incident_id, actor="ops@onecall.demo", note="handled")
        assert incident.status == IncidentStatus.CLOSED
        assert incident.closed_at is not None
        data = emergency.serialize_incident(incident)
        assert data["simulation_label"] == "SIMULATED ESCALATION"
        assert data["simulated"] is True
        assert data["caller_phone_masked"].endswith("0305")


def test_all_emergency_kinds_get_guidance(ctx):
    cases = {
        "medical": "My mother is having a seizure",
        "fire": "My house is on fire",
        "accident": "There was a car accident on the bridge",
        "safety": "Someone is attacking me",
        "rescue": "A child is drowning",
    }
    for index, (kind, utterance) in enumerate(cases.items()):
        ids = start_call(ctx, phone=f"+234-800-555-04{index:02d}")
        reply = say(ctx, ids, utterance)
        assert "112" in reply, kind
        assert "simulated" in reply.lower(), kind
        assert state_of(ctx, ids)["emergency_kind"] == kind
