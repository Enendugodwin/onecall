"""TwiML generation for incoming ONECALL calls using Conversation Relay."""

from __future__ import annotations

from twilio.twiml.voice_response import Connect, ConversationRelay, Parameter, VoiceResponse

from ..config import Settings


def build_incoming_call_twiml(settings: Settings, *, from_number: str | None = None) -> str:
    """Return TwiML that connects the caller to ONECALL's real-time relay."""
    response = VoiceResponse()
    connect = Connect(action=f"{settings.public_origin}{settings.twilio_connect_action_path}")
    relay = ConversationRelay(
        url=settings.relay_ws_url,
        welcome_greeting=settings.twilio_welcome_greeting,
        language=settings.twilio_language,
        tts_provider=settings.twilio_tts_provider,
        voice=settings.twilio_voice,
        transcription_provider=settings.twilio_transcription_provider,
        interruptible="speech",
        hints=settings.twilio_hints,
    )
    if from_number:
        relay.parameter(name="callerNumber", value=from_number)
    connect.append(relay)
    response.append(connect)
    return str(response)


def build_connect_action_twiml(message: str | None = None) -> str:
    """TwiML returned when the Conversation Relay session ends."""
    response = VoiceResponse()
    if message:
        response.say(message)
    response.hangup()
    return str(response)
