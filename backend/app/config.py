"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("onecall.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -------------------------------------------------------
    app_name: str = "ONECALL"
    app_version: str = "0.1.0"
    environment: str = "development"  # development | test | production
    debug: bool = False
    log_level: str = "INFO"

    # --- Database ----------------------------------------------------------
    database_url: str = "sqlite:///./data/onecall.db"
    auto_create_tables: bool = True

    # --- Public URL / proxies ---------------------------------------------
    # Public HTTPS origin Twilio reaches (ngrok, VPS domain, ...). Used for
    # TwiML callback URLs and webhook signature validation.
    public_base_url: str = "http://localhost:8000"
    # Optional browser-facing origin for links sent to callers (tracking page).
    # Defaults to PUBLIC_BASE_URL when empty (same-origin nginx deployment).
    frontend_base_url: str = ""
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Twilio Voice ------------------------------------------------------
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_api_key: str = ""
    twilio_api_secret: str = ""
    twilio_phone_number: str = ""
    twilio_validate_signatures: bool = True
    twilio_tts_provider: str = "Google"
    twilio_voice: str = "en-US-Chirp3-HD-Aoede"
    twilio_transcription_provider: str = "Deepgram"
    twilio_language: str = "en-US"
    twilio_welcome_greeting: str = (
        "Thanks for calling ONECALL. Tell me what you need help with."
    )
    twilio_hints: str = (
        "ONECALL,Lekki,Yaba,Ikeja,mechanic,electrician,plumber,towing,ambulance"
    )
    twilio_relay_path: str = "/ws/relay"
    twilio_connect_action_path: str = "/twiml/connect-action"

    # --- Emergency connection ----------------------------------------------
    # simulated: never contact anyone outside ONECALL (default, safest).
    # transfer : reroute the caller's live call to the configured destination(s).
    # bridge   : ONECALL places an outbound call to the destination(s) and joins
    #            the responder with the caller in a conference bridge.
    # Live modes only activate when Twilio credentials, TWILIO_PHONE_NUMBER and at
    # least one E.164 destination are configured. Only point this at a destination
    # you are authorised to call (e.g. your own safety desk or an agreed PSAP line).
    emergency_connect_mode: str = "simulated"
    emergency_destination_numbers: str = ""
    emergency_destination_label: str = "emergency services"
    emergency_dial_timeout_seconds: int = 25

    # --- Call routing to businesses (contact directory) --------------------
    # simulated: never transfer; the agent tells the caller routing is disabled
    #            in this demo and reads out the directory number instead.
    # transfer : reroute the caller's live call to the directory entry's number.
    # bridge   : ONECALL calls the directory entry and bridges the caller.
    # Live modes require Twilio credentials + TWILIO_PHONE_NUMBER and only route
    # to active directory entries. Seeded demo entries carry fictional numbers.
    call_routing_mode: str = "simulated"

    # --- LLM ---------------------------------------------------------------
    # auto: use OpenAI-compatible API when a key is configured, otherwise the
    # clearly labelled deterministic local adapter. scripted: always local.
    llm_mode: str = "auto"
    openai_api_key: str = ""
    openai_base_url: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 8.0
    llm_max_tool_iterations: int = 6

    # --- Auth --------------------------------------------------------------
    jwt_secret: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 720

    # --- Dispatch ----------------------------------------------------------
    offer_timeout_seconds: int = 45
    sweeper_interval_seconds: float = 2.0
    sweeper_enabled: bool = True

    # --- Demo data ---------------------------------------------------------
    seed_demo_data: bool = True
    demo_password: str = "OneCall-Demo-2027!"

    # --- Demo mode ---------------------------------------------------------
    # Exposes /api/demo/* and the /demo page: guided scenarios and an interactive
    # in-browser call simulator that drive the real orchestrator/tools/database.
    # Demo sessions use fictional +1 555 01xx phone numbers, never send real SMS
    # and never execute live call handoffs. Set false to disable for production.
    demo_mode: bool = True

    # --- Rate limiting -----------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 600
    login_rate_limit_per_minute: int = 20

    # --- Derived helpers ---------------------------------------------------
    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def public_origin(self) -> str:
        return self.public_base_url.rstrip("/")

    @property
    def web_base_url(self) -> str:
        """Origin used for caller-facing links (tracking page, map links)."""
        return (self.frontend_base_url or self.public_base_url).rstrip("/")

    @property
    def public_host(self) -> str:
        return urlparse(self.public_origin).netloc

    @property
    def ws_scheme(self) -> str:
        parsed = urlparse(self.public_origin)
        return "wss" if parsed.scheme == "https" else "ws"

    @property
    def relay_ws_url(self) -> str:
        return f"{self.ws_scheme}://{self.public_host}{self.twilio_relay_path}"

    @property
    def signature_validation_active(self) -> bool:
        return bool(self.twilio_validate_signatures and self.twilio_auth_token)

    @property
    def twilio_rest_configured(self) -> bool:
        """True when REST credentials exist (Auth Token or API Key + secret)."""
        return bool(
            self.twilio_account_sid
            and (
                self.twilio_auth_token
                or (self.twilio_api_key and self.twilio_api_secret)
            )
        )

    @property
    def notifications_mode(self) -> str:
        if self.twilio_rest_configured and self.twilio_phone_number:
            return "twilio"
        return "simulated"

    @property
    def emergency_destinations(self) -> list[str]:
        """Valid E.164 destinations, in the order they should be tried."""
        result: list[str] = []
        for candidate in (self.emergency_destination_numbers or "").split(","):
            number = candidate.strip()
            if number and re.fullmatch(r"\+[1-9]\d{6,14}", number) and number not in result:
                result.append(number)
        return result

    @property
    def emergency_connect_configured(self) -> bool:
        mode = (self.emergency_connect_mode or "simulated").lower().strip()
        return bool(
            mode in ("transfer", "bridge")
            and self.emergency_destinations
            and self.twilio_rest_configured
            and self.twilio_phone_number
        )

    @property
    def resolved_emergency_connect_mode(self) -> str:
        """``simulated`` unless a live mode is fully configured."""
        if self.emergency_connect_configured:
            return (self.emergency_connect_mode or "simulated").lower().strip()
        return "simulated"

    @property
    def emergency_live(self) -> bool:
        return self.resolved_emergency_connect_mode in ("transfer", "bridge")

    @property
    def resolved_call_routing_mode(self) -> str:
        """``simulated`` unless Twilio is configured and a live mode was requested."""
        mode = (self.call_routing_mode or "simulated").lower().strip()
        if mode in ("transfer", "bridge") and self.twilio_rest_configured and self.twilio_phone_number:
            return mode
        return "simulated"

    @property
    def call_routing_live(self) -> bool:
        return self.resolved_call_routing_mode in ("transfer", "bridge")

    @property
    def effective_llm_mode(self) -> str:
        """Resolve ``llm_mode`` into ``openai`` or ``scripted``."""
        mode = (self.llm_mode or "auto").lower().strip()
        if mode == "scripted":
            return "scripted"
        if self.openai_api_key:
            return "openai"
        return "scripted"

    def validate_for_environment(self) -> None:
        """Log warnings for unsafe production configuration."""
        requested = (self.emergency_connect_mode or "simulated").lower().strip()
        if requested in ("transfer", "bridge") and not self.emergency_connect_configured:
            logger.warning(
                "EMERGENCY_CONNECT_MODE=%s was requested but Twilio credentials, "
                "TWILIO_PHONE_NUMBER and valid EMERGENCY_DESTINATION_NUMBERS are not all "
                "configured; emergency connection falls back to SIMULATED mode.",
                requested,
            )
        elif self.emergency_connect_configured:
            logger.warning(
                "LIVE emergency connection is active (mode=%s, destination=%s). The destination "
                "is %s. Only use destinations you are authorised to call.",
                requested,
                self.emergency_destination_label,
                ", ".join(self.emergency_destinations),
            )
        routing_requested = (self.call_routing_mode or "simulated").lower().strip()
        if routing_requested in ("transfer", "bridge") and not self.call_routing_live:
            logger.warning(
                "CALL_ROUTING_MODE=%s was requested but Twilio credentials / TWILIO_PHONE_NUMBER "
                "are incomplete; live call routing falls back to SIMULATED.",
                routing_requested,
            )
        elif self.call_routing_live:
            logger.warning(
                "LIVE call routing is active (mode=%s). Transfers go to numbers in the contact directory.",
                self.resolved_call_routing_mode,
            )
        if self.demo_mode:
            logger.info(
                "DEMO_MODE is enabled: /api/demo/* and /demo are publicly reachable and can create "
                "demo calls/bookings. Set DEMO_MODE=false to disable."
            )
        if self.environment == "production":
            if self.jwt_secret == "dev-only-change-me" or len(self.jwt_secret) < 24:
                logger.warning(
                    "JWT_SECRET is weak or default. Set a long random value in production."
                )
            if not self.twilio_auth_token:
                logger.warning(
                    "TWILIO_AUTH_TOKEN is not set: webhook signature validation is OFF."
                )
            if self.auto_create_tables:
                logger.warning(
                    "AUTO_CREATE_TABLES is on in production; prefer Alembic migrations."
                )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
