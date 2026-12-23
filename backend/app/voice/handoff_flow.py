"""Execute Conversation Relay handoffs for live connections.

Two handoff kinds share the same plumbing:
  * ``emergency`` — live emergency connection (transfer or outbound bridge).
  * ``route``     — routing a caller to a business / customer-support line from
                    the contact directory (transfer or outbound bridge).

Handoff payload (sent to Twilio as ``handoffData`` on the WebSocket ``end``
message and returned to ``/twiml/connect-action``):

    {"kind": "emergency", "incident_id": "...", "mode": "transfer"|"bridge"}
    {"kind": "route",     "route_id": "...",    "mode": "transfer"|"bridge"}

From there Twilio executes the TwiML returned by ``/twiml/connect-action``:

  transfer → ``<Dial action=...><Number>destination</Number>…</Dial>`` reroutes
             the caller's live call leg directly to the destination.
  bridge   → ONECALL places an outbound call to the destination (status
             callbacks + token-protected responder TwiML) and holds the caller
             in a conference room until the responder joins. Either side
             hanging up ends the bridge.
"""

from __future__ import annotations

import logging
from typing import Any

from ..enums import EmergencyConnectStatus
from ..models import Call, CallRoute, EmergencyIncident
from ..services import call_routing, emergency_connect
from ..services.emergency_connect import action_token
from . import emergency_twiml as twiml

logger = logging.getLogger("onecall.handoff")

_TERMINAL = {
    EmergencyConnectStatus.COMPLETED,
    EmergencyConnectStatus.FAILED,
    EmergencyConnectStatus.CANCELLED,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_or_none(value: Any) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _caller_sid(db, call_id: str | None, params: dict) -> str | None:
    if call_id:
        call = db.get(Call, call_id)
        if call is not None and call.twilio_call_sid:
            return call.twilio_call_sid
    return params.get("CallSid") or None


def _emergency_announcement(incident: EmergencyIncident) -> str:
    parts = ["Emergency call from ONECALL."]
    description = (incident.description or "").strip().replace("\n", " ")
    if description:
        parts.append(f"The caller reported: {description[:200]}.")
    if incident.location_text:
        parts.append(f"Location: {incident.location_text}.")
    parts.append("Connecting you to the caller now.")
    return " ".join(parts)


def _route_announcement(route: CallRoute) -> str:
    return f"Call from ONECALL. A caller would like to speak with {route.label}. Connecting you now."


def _try_update_call(ctx, call_sid: str | None, *, twiml: str | None = None, status: str | None = None) -> bool:
    if not call_sid or ctx.telephony is None:
        return False
    try:
        ctx.telephony.update_call(call_sid, twiml=twiml, status=status)
        return True
    except Exception as exc:  # pragma: no cover - depends on Twilio availability
        logger.warning("Could not update call %s: %s", call_sid, exc)
        return False


def _redirect_caller(ctx, db, *, call_id: str | None, fallback_sid: str | None, label: str) -> None:
    sid = fallback_sid
    if not sid and call_id:
        call = db.get(Call, call_id)
        sid = call.twilio_call_sid if call is not None else None
    if sid:
        _try_update_call(ctx, sid, twiml=twiml.build_connect_failed_twiml(label))


# ---------------------------------------------------------------------------
# 1) /twiml/connect-action with HandoffData → TwiML that starts the connection
# ---------------------------------------------------------------------------
def execute_handoff(ctx, handoff: dict, params: dict) -> str:
    kind = str(handoff.get("kind") or ("emergency" if handoff.get("incident_id") else ""))
    if kind == "emergency":
        return _execute_emergency_handoff(ctx, handoff, params)
    if kind == "route":
        return _execute_route_handoff(ctx, handoff, params)
    logger.warning("Unknown handoff payload: %s", handoff)
    return twiml.build_connect_failed_twiml("emergency services")


def _execute_emergency_handoff(ctx, handoff: dict, params: dict) -> str:
    settings = ctx.settings
    incident_id = str(handoff.get("incident_id") or "")
    mode = str(handoff.get("mode") or "")
    label = settings.emergency_destination_label or "emergency services"
    destinations = settings.emergency_destinations

    if not incident_id or mode not in ("transfer", "bridge") or not destinations or not settings.emergency_live:
        return twiml.build_connect_failed_twiml(label)

    with ctx.session() as db:
        incident = db.get(EmergencyIncident, incident_id)
        if incident is None:
            return twiml.build_connect_failed_twiml(label)

        token = action_token(settings.jwt_secret, "emergency", incident.id)
        dial_url = (
            f"{settings.public_origin}/twiml/dial-action"
            f"?kind=emergency&id={incident.id}&token={token}"
        )

        if mode == "transfer":
            emergency_connect.mark_transfer_dialing(
                db, incident, destination=destinations[0], emit=ctx.emit
            )
            return twiml.build_transfer_twiml(
                destinations,
                caller_id=settings.twilio_phone_number,
                action_url=dial_url,
                timeout=settings.emergency_dial_timeout_seconds,
            )

        # bridge: call the destination on the caller's behalf and join them.
        telephony = ctx.telephony
        if telephony is None:
            emergency_connect.mark_failed(
                db, incident, reason="telephony client is not configured", emit=ctx.emit
            )
            return twiml.build_connect_failed_twiml(label)

        responder_url = (
            f"{settings.public_origin}/twiml/responder"
            f"?kind=emergency&id={incident.id}&token={token}"
        )
        status_url = (
            f"{settings.public_origin}/voice/connect-status"
            f"?kind=emergency&id={incident.id}&token={token}"
        )
        outbound_sid: str | None = None
        used_destination = destinations[0]
        errors: list[str] = []
        for destination in destinations:
            try:
                outbound_sid = telephony.create_call(
                    to=destination,
                    from_=settings.twilio_phone_number,
                    url=responder_url,
                    status_callback=status_url,
                    status_callback_events=["initiated", "ringing", "answered", "completed"],
                    timeout=settings.emergency_dial_timeout_seconds,
                )
                used_destination = destination
                break
            except Exception as exc:
                errors.append(str(exc)[:160])
                logger.warning("Outbound emergency call could not be created: %s", exc)
        if not outbound_sid:
            emergency_connect.mark_failed(
                db,
                incident,
                reason="could not place outbound call" + (f": {errors[-1]}" if errors else ""),
                emit=ctx.emit,
            )
            return twiml.build_connect_failed_twiml(label)

        emergency_connect.mark_outbound_started(
            db,
            incident,
            destination=used_destination,
            outbound_call_sid=outbound_sid,
            emit=ctx.emit,
        )
        return twiml.build_caller_bridge_twiml(
            twiml.build_room_name(incident.id), action_url=dial_url
        )


def _execute_route_handoff(ctx, handoff: dict, params: dict) -> str:
    settings = ctx.settings
    route_id = str(handoff.get("route_id") or "")
    mode = str(handoff.get("mode") or "")
    if not route_id or mode not in ("transfer", "bridge"):
        return twiml.build_connect_failed_twiml("that number")

    with ctx.session() as db:
        route = db.get(CallRoute, route_id)
        if route is None:
            return twiml.build_connect_failed_twiml("that number")
        label = route.label or "that number"
        destinations = [str(d) for d in (route.destinations or []) if d]
        if not destinations or not settings.call_routing_live:
            call_routing.mark_route_failed(db, route, reason="destination unavailable", emit=ctx.emit)
            return twiml.build_connect_failed_twiml(label)

        token = action_token(settings.jwt_secret, "route", route.id)
        dial_url = (
            f"{settings.public_origin}/twiml/dial-action"
            f"?kind=route&id={route.id}&token={token}"
        )

        if mode == "transfer":
            call_routing.mark_route_transfer_dialing(
                db, route, destination=destinations[0], emit=ctx.emit
            )
            return twiml.build_transfer_twiml(
                destinations,
                caller_id=settings.twilio_phone_number,
                action_url=dial_url,
                timeout=settings.emergency_dial_timeout_seconds,
            )

        telephony = ctx.telephony
        if telephony is None:
            call_routing.mark_route_failed(db, route, reason="telephony client is not configured", emit=ctx.emit)
            return twiml.build_connect_failed_twiml(label)

        responder_url = (
            f"{settings.public_origin}/twiml/responder"
            f"?kind=route&id={route.id}&token={token}"
        )
        status_url = (
            f"{settings.public_origin}/voice/connect-status"
            f"?kind=route&id={route.id}&token={token}"
        )
        outbound_sid: str | None = None
        used_destination = destinations[0]
        errors: list[str] = []
        for destination in destinations:
            try:
                outbound_sid = telephony.create_call(
                    to=destination,
                    from_=settings.twilio_phone_number,
                    url=responder_url,
                    status_callback=status_url,
                    status_callback_events=["initiated", "ringing", "answered", "completed"],
                    timeout=settings.emergency_dial_timeout_seconds,
                )
                used_destination = destination
                break
            except Exception as exc:
                errors.append(str(exc)[:160])
                logger.warning("Outbound routed call could not be created: %s", exc)
        if not outbound_sid:
            call_routing.mark_route_failed(
                db,
                route,
                reason="could not place outbound call" + (f": {errors[-1]}" if errors else ""),
                emit=ctx.emit,
            )
            return twiml.build_connect_failed_twiml(label)

        call_routing.mark_route_outbound_started(
            db,
            route,
            destination=used_destination,
            outbound_call_sid=outbound_sid,
            caller_call_sid=_caller_sid(db, route.call_id, params),
            emit=ctx.emit,
        )
        return twiml.build_caller_bridge_twiml(
            twiml.build_room_name(route.id), action_url=dial_url
        )


# ---------------------------------------------------------------------------
# 2) Responder leg TwiML (token protected) — serves the outbound call leg
# ---------------------------------------------------------------------------
def responder_twiml(ctx, kind: str, entity_id: str) -> str:
    settings = ctx.settings
    with ctx.session() as db:
        if kind == "emergency":
            incident = db.get(EmergencyIncident, entity_id)
            if incident is None:
                return twiml.build_emergency_call_ended_twiml()
            token = action_token(settings.jwt_secret, "emergency", incident.id)
            dial_url = (
                f"{settings.public_origin}/twiml/dial-action"
                f"?kind=emergency&id={incident.id}&token={token}"
            )
            return twiml.build_responder_twiml(
                twiml.build_room_name(incident.id),
                announcement=_emergency_announcement(incident),
                action_url=dial_url,
            )
        route = db.get(CallRoute, entity_id)
        if route is None:
            return twiml.build_emergency_call_ended_twiml()
        token = action_token(settings.jwt_secret, "route", route.id)
        dial_url = (
            f"{settings.public_origin}/twiml/dial-action"
            f"?kind=route&id={route.id}&token={token}"
        )
        return twiml.build_responder_twiml(
            twiml.build_room_name(route.id),
            announcement=_route_announcement(route),
            action_url=dial_url,
        )


# ---------------------------------------------------------------------------
# 3) Dial action — Twilio reports how the <Dial> ended (caller's leg)
# ---------------------------------------------------------------------------
def finish_dial(ctx, kind: str, entity_id: str, params: dict) -> str:
    dial_status = (params.get("DialCallStatus") or "").lower()
    duration = _int_or_none(params.get("DialCallDuration"))

    if kind == "emergency":
        label = ctx.settings.emergency_destination_label or "emergency services"
        with ctx.session() as db:
            incident = db.get(EmergencyIncident, entity_id)
            if incident is None:
                return twiml.build_emergency_call_ended_twiml()
            was_terminal = incident.connect_status in _TERMINAL
            if dial_status == "completed":
                emergency_connect.mark_completed(
                    db, incident, duration_seconds=duration, emit=ctx.emit
                )
                return twiml.build_emergency_call_ended_twiml()
            if dial_status in ("canceled", "cancelled"):
                emergency_connect.mark_cancelled(db, incident, emit=ctx.emit)
                if incident.connect_mode == "bridge" and not was_terminal:
                    _try_update_call(ctx, incident.connect_call_sid, status="canceled")
                return twiml.build_emergency_call_ended_twiml()
            emergency_connect.mark_failed(
                db, incident, reason=f"dial {dial_status or 'failed'}", emit=ctx.emit
            )
            if incident.connect_mode == "bridge" and not was_terminal:
                _try_update_call(ctx, incident.connect_call_sid, status="canceled")
            return twiml.build_connect_failed_twiml(label)

    if kind == "route":
        with ctx.session() as db:
            route = db.get(CallRoute, entity_id)
            if route is None:
                return twiml.build_emergency_call_ended_twiml()
            label = route.label or "that number"
            was_terminal = route.status in _TERMINAL
            if dial_status == "completed":
                call_routing.mark_route_completed(
                    db, route, duration_seconds=duration, emit=ctx.emit
                )
                return twiml.build_emergency_call_ended_twiml()
            if dial_status in ("canceled", "cancelled"):
                call_routing.mark_route_cancelled(db, route, emit=ctx.emit)
                if route.mode == "bridge" and not was_terminal:
                    _try_update_call(ctx, route.outbound_call_sid, status="canceled")
                return twiml.build_emergency_call_ended_twiml()
            call_routing.mark_route_failed(
                db, route, reason=f"dial {dial_status or 'failed'}", emit=ctx.emit
            )
            if route.mode == "bridge" and not was_terminal:
                _try_update_call(ctx, route.outbound_call_sid, status="canceled")
            return twiml.build_connect_failed_twiml(label)

    return twiml.build_emergency_call_ended_twiml()


# ---------------------------------------------------------------------------
# 4) Outbound leg status callback (bridge mode)
# ---------------------------------------------------------------------------
def outbound_status(ctx, kind: str, entity_id: str, call_status: str, params: dict) -> None:
    status_value = (call_status or "").lower()

    if kind == "emergency":
        label = ctx.settings.emergency_destination_label or "emergency services"
        with ctx.session() as db:
            incident = db.get(EmergencyIncident, entity_id)
            if incident is None or incident.connect_mode != "bridge":
                return
            if status_value in ("in-progress", "answered"):
                emergency_connect.mark_connected(db, incident, emit=ctx.emit)
                return
            if status_value == "completed":
                if incident.connect_status == EmergencyConnectStatus.CONNECTED:
                    emergency_connect.mark_completed(db, incident, emit=ctx.emit)
                elif incident.connect_status not in _TERMINAL:
                    emergency_connect.mark_failed(
                        db,
                        incident,
                        reason="outbound call ended before it was answered",
                        emit=ctx.emit,
                    )
                    _redirect_caller(ctx, db, call_id=incident.call_id, fallback_sid=None, label=label)
                return
            if status_value in ("busy", "no-answer", "failed", "canceled"):
                failed = emergency_connect.mark_failed(
                    db, incident, reason=f"outbound call {status_value}", emit=ctx.emit
                )
                if failed:
                    _redirect_caller(ctx, db, call_id=incident.call_id, fallback_sid=None, label=label)
        return

    if kind == "route":
        with ctx.session() as db:
            route = db.get(CallRoute, entity_id)
            if route is None or route.mode != "bridge":
                return
            label = route.label or "that number"
            if status_value in ("in-progress", "answered"):
                call_routing.mark_route_connected(db, route, emit=ctx.emit)
                return
            if status_value == "completed":
                if route.status == EmergencyConnectStatus.CONNECTED:
                    call_routing.mark_route_completed(db, route, emit=ctx.emit)
                elif route.status not in _TERMINAL:
                    call_routing.mark_route_failed(
                        db,
                        route,
                        reason="outbound call ended before it was answered",
                        emit=ctx.emit,
                    )
                    _redirect_caller(ctx, db, call_id=route.call_id, fallback_sid=route.caller_call_sid, label=label)
                return
            if status_value in ("busy", "no-answer", "failed", "canceled"):
                failed = call_routing.mark_route_failed(
                    db, route, reason=f"outbound call {status_value}", emit=ctx.emit
                )
                if failed:
                    _redirect_caller(ctx, db, call_id=route.call_id, fallback_sid=route.caller_call_sid, label=label)
