"""Shared pytest fixtures for the ONECALL backend test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import seed_demo  # noqa: E402

TEST_PASSWORD = "Test-Demo-Pass-1!"


@pytest.fixture
def settings(tmp_path) -> Settings:
    # Each test gets its own file-backed SQLite database so that worker
    # threads (Conversation Relay runs turns in a thread) use separate
    # connections, mirroring production where PostgreSQL is used.
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'onecall-test.db').as_posix()}",
        auto_create_tables=True,
        sweeper_enabled=False,
        rate_limit_enabled=False,
        twilio_validate_signatures=True,
        twilio_auth_token="",
        twilio_account_sid="",
        twilio_phone_number="",
        llm_mode="scripted",
        openai_api_key="",
        demo_password=TEST_PASSWORD,
        offer_timeout_seconds=45,
        public_base_url="http://testserver",
        seed_demo_data=True,
        jwt_secret="test-only-jwt-secret-key-0123456789abcdef0123456789",
    )


@pytest.fixture
def app(settings: Settings):
    application = create_app(settings)
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    return application


@pytest.fixture
def ctx(app):
    return app.state.ctx


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
