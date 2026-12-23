"""Demo Mode API: guided scenarios + interactive in-browser call simulator.

Mounted only when ``settings.demo_mode`` is true (otherwise these routes 404).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..services import demo
from .deps import get_ctx

router = APIRouter(prefix="/api/demo", tags=["demo"])


class DemoMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class DemoTextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1600)


class DemoProviderActionRequest(BaseModel):
    action: str = Field(pattern="^(accept|decline)$")
    eta_minutes: int | None = Field(default=None, ge=5, le=240)
    reason: str | None = Field(default=None, max_length=240)


@router.get("/scenarios")
def list_scenarios(request: Request) -> dict:
    get_ctx(request)
    return {
        "demo_mode": True,
        "scenarios": demo.list_scenarios(),
        "notice": demo.DEMO_MODE_NOTICE,
        "greeting": demo.DEMO_GREETING,
    }


@router.post("/sessions")
def create_session(request: Request) -> dict:
    return demo.start_demo_call(get_ctx(request))


@router.post("/sessions/{session_id}/messages")
def send_message(session_id: str, payload: DemoMessageRequest, request: Request) -> dict:
    return demo.demo_say(get_ctx(request), session_id, payload.text)


@router.post("/sessions/{session_id}/text")
def send_caller_text(session_id: str, payload: DemoTextRequest, request: Request) -> dict:
    """Simulate the caller texting the ONECALL number mid-call (synthetic, no real SMS)."""
    return demo.demo_caller_text(get_ctx(request), session_id, payload.text)


@router.post("/sessions/{session_id}/provider-action")
def provider_action(
    session_id: str, payload: DemoProviderActionRequest, request: Request
) -> dict:
    return demo.demo_provider_action(
        get_ctx(request),
        session_id,
        action=payload.action,
        eta_minutes=payload.eta_minutes,
        reason=payload.reason,
    )


@router.post("/sessions/{session_id}/end")
def end_session(session_id: str, request: Request) -> dict:
    return demo.end_demo_call(get_ctx(request), session_id)


@router.post("/scenarios/{scenario_id}/run")
def run_scenario(scenario_id: str, request: Request) -> dict:
    return demo.run_scenario(get_ctx(request), scenario_id)
