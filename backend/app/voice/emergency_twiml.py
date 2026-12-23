"""TwiML builders for the live emergency connection flows."""

from __future__ import annotations

from twilio.twiml.voice_response import Dial, VoiceResponse

FALLBACK_NUMBER_HINT = "112"


def build_room_name(incident_id: str) -> str:
    """Conference room for a bridged emergency call (Twilio-safe characters)."""
    return "onecall_" + incident_id.replace("-", "")


def build_transfer_twiml(
    destinations: list[str],
    *,
    caller_id: str | None,
    action_url: str,
    timeout: int = 25,
) -> str:
    """Reroute the caller's live leg to the emergency destination(s).

    Twilio dials each ``<Number>`` in order until one answers. When the called
    party (or the caller) hangs up, Twilio requests ``action_url`` with
    ``DialCallStatus`` so the incident can be closed out.
    """
    response = VoiceResponse()
    kwargs: dict[str, object] = {"action": action_url, "method": "POST", "timeout": timeout}
    if caller_id:
        kwargs["caller_id"] = caller_id
    dial = Dial(**kwargs)
    for destination in destinations:
        dial.number(destination)
    response.append(dial)
    return str(response)


def build_caller_bridge_twiml(room: str, *, action_url: str) -> str:
    """Hold the caller in a conference room while the responder leg is called."""
    response = VoiceResponse()
    dial = Dial(action=action_url, method="POST")
    dial.conference(
        room,
        start_conference_on_enter=True,
        end_conference_on_exit=True,
        beep=False,
    )
    response.append(dial)
    return str(response)


def build_responder_twiml(room: str, *, announcement: str, action_url: str) -> str:
    """Twiml served to the outbound responder leg ONECALL places on the caller's behalf."""
    response = VoiceResponse()
    if announcement:
        response.say(announcement, voice="Polly.Joanna")
    dial = Dial(action=action_url, method="POST")
    dial.conference(
        room,
        start_conference_on_enter=True,
        end_conference_on_exit=True,
        beep=False,
    )
    response.append(dial)
    return str(response)


def build_connect_failed_twiml(label: str) -> str:
    """Spoken fallback when the configured destination could not be reached."""
    safe_label = (label or "emergency services").strip() or "emergency services"
    response = VoiceResponse()
    response.say(
        f"We could not connect you to {safe_label}. Please call {FALLBACK_NUMBER_HINT} directly now. "
        "Your details have been recorded by our operations team.",
        voice="Polly.Joanna",
    )
    response.hangup()
    return str(response)


def build_emergency_call_ended_twiml() -> str:
    response = VoiceResponse()
    response.say("The emergency call has ended. Goodbye.", voice="Polly.Joanna")
    response.hangup()
    return str(response)
