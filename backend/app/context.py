"""Application context: settings, database, hub, sender, orchestrator."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from .agent.llm_agent import LLMClient
from .agent.orchestrator import Orchestrator
from .config import Settings
from .database import make_engine, make_session_factory
from .events import EventHub
from .models import Base
from .services.notifications import DemoModeSender, NotificationSender, build_sender
from .voice.emergency_connector import TelephonyClient, build_telephony_client


@dataclass
class AppContext:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    hub: EventHub
    sender: NotificationSender
    orchestrator: Orchestrator
    telephony: TelephonyClient | None = None
    demo_sender: NotificationSender | None = None
    demo_orchestrator: Orchestrator | None = None

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def emit(self, event: dict) -> None:
        self.hub.publish(event)


def build_context(
    settings: Settings,
    *,
    llm_client: LLMClient | None = None,
    sender: NotificationSender | None = None,
    hub: EventHub | None = None,
    telephony_client: TelephonyClient | None = None,
) -> AppContext:
    settings.validate_for_environment()
    engine = make_engine(settings.database_url)
    if settings.auto_create_tables:
        Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)
    hub = hub or EventHub()
    sender = sender or build_sender(settings)
    telephony = telephony_client if telephony_client is not None else build_telephony_client(settings)
    orchestrator = Orchestrator(settings, sender=sender, hub=hub, llm_client=llm_client)
    # Demo Mode conversations use their own orchestrator + sender so they can
    # never send a real SMS, whatever the deployment's Twilio settings are.
    demo_sender = DemoModeSender()
    demo_orchestrator = Orchestrator(settings, sender=demo_sender, hub=hub, llm_client=llm_client)
    return AppContext(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        hub=hub,
        sender=sender,
        orchestrator=orchestrator,
        telephony=telephony,
        demo_sender=demo_sender,
        demo_orchestrator=demo_orchestrator,
    )
