"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import logging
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
    def notifications_mode(self) -> str:
        if self.twilio_account_sid and self.twilio_auth_token and (
            self.twilio_phone_number
        ):
            return "twilio"
        return "simulated"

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
