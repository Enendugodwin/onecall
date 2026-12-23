"""SQLAlchemy ORM models for ONECALL.

Portable between SQLite (development / tests) and PostgreSQL + PostGIS
(production). Geographic distance is computed either with PostGIS (PostgreSQL)
or in Python (SQLite) by ``app.services.providers``.
"""

from __future__ import annotations

import secrets
from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .enums import (
    AccountStatus,
    ApprovalStatus,
    BookingStatus,
    CallStatus,
    EscalationStatus,
    IncidentStatus,
    OfferStatus,
    QuoteStatus,
    Role,
    ServiceRequestStatus,
    Urgency,
    VerificationStatus,
)
from .timeutil import utcnow


def new_id() -> str:
    return str(uuid4())


_REFERENCE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_booking_reference() -> str:
    return "OC-" + "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(6))


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=Role.CALLER)
    display_name: Mapped[str] = mapped_column(String(160), default="")
    provider_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("providers.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Caller(Base):
    __tablename__ = "callers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    phone: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Personal-assistant memory: the last location the caller used for a service.
    saved_location_text: Mapped[str | None] = mapped_column(String(240), nullable=True)
    saved_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    saved_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    saved_location_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Provider(Base):
    __tablename__ = "providers"
    __table_args__ = (
        Index("ix_providers_dispatch", "category", "availability", "verification_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(32), default="")
    contact_email: Mapped[str] = mapped_column(String(160), default="")
    address: Mapped[str] = mapped_column(String(240), default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    service_radius_km: Mapped[float] = mapped_column(Float, default=10.0)
    verification_status: Mapped[str] = mapped_column(
        String(32), default=VerificationStatus.PENDING_VERIFICATION
    )
    verification_label: Mapped[str] = mapped_column(String(64), default="DEMO VERIFIED")
    account_status: Mapped[str] = mapped_column(String(16), default=AccountStatus.ACTIVE)
    availability: Mapped[bool] = mapped_column(Boolean, default=True)
    available_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rating: Mapped[float] = mapped_column(Float, default=4.5)
    completed_jobs: Mapped[int] = mapped_column(Integer, default=0)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    services: Mapped[list[ProviderService]] = relationship(
        back_populates="provider", cascade="all, delete-orphan", lazy="selectin"
    )


class ProviderService(Base):
    __tablename__ = "provider_services"
    __table_args__ = (UniqueConstraint("provider_id", "service_type", name="uq_provider_service"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("providers.id", ondelete="CASCADE"), index=True
    )
    service_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(240), default="")
    base_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    quote_method: Mapped[str] = mapped_column(String(24), default="fixed")
    default_eta_minutes: Mapped[int] = mapped_column(Integer, default=30)

    provider: Mapped[Provider] = relationship(back_populates="services")


class ServiceRequest(Base):
    __tablename__ = "service_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    caller_id: Mapped[str] = mapped_column(String(36), ForeignKey("callers.id"), index=True)
    call_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("calls.id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    location_text: Mapped[str] = mapped_column(String(240), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    urgency: Mapped[str] = mapped_column(String(16), default=Urgency.NORMAL)
    status: Mapped[str] = mapped_column(String(20), default=ServiceRequestStatus.OPEN)
    approval_status: Mapped[str] = mapped_column(String(16), default=ApprovalStatus.PENDING)
    approved_provider_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    approved_eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(120), unique=True, nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Quote(Base):
    __tablename__ = "quotes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    service_request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("service_requests.id"), index=True
    )
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), index=True)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    eta_minutes: Mapped[int] = mapped_column(Integer, default=30)
    quote_method: Mapped[str] = mapped_column(String(24), default="fixed")
    notes: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(16), default=QuoteStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    reference: Mapped[str] = mapped_column(
        String(16), unique=True, index=True, default=new_booking_reference
    )
    service_request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("service_requests.id"), index=True
    )
    caller_id: Mapped[str] = mapped_column(String(36), ForeignKey("callers.id"), index=True)
    provider_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("providers.id"), nullable=True, index=True
    )
    quote_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("quotes.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default=BookingStatus.DRAFT, index=True)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    location_text: Mapped[str] = mapped_column(String(240), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(120), unique=True, nullable=True, index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    provider: Mapped[Provider | None] = relationship(lazy="joined")
    offers: Mapped[list[ProviderOffer]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", lazy="selectin"
    )


class ProviderOffer(Base):
    __tablename__ = "provider_offers"
    __table_args__ = (
        UniqueConstraint("booking_id", "provider_id", name="uq_offer_booking_provider"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    booking_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default=OfferStatus.SENT, index=True)
    amount_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    eta_minutes: Mapped[int] = mapped_column(Integer, default=30)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    response_note: Mapped[str | None] = mapped_column(String(240), nullable=True)

    booking: Mapped[Booking] = relationship(back_populates="offers")
    provider: Mapped[Provider] = relationship(lazy="joined")


class DispatchEvent(Base):
    """Immutable append-only record of every dispatch / booking transition."""

    __tablename__ = "dispatch_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    booking_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    service_request_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    emergency_incident_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    call_route_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    message: Mapped[str] = mapped_column(String(400), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class EmergencyIncident(Base):
    __tablename__ = "emergency_incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    call_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    caller_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    caller_phone: Mapped[str] = mapped_column(String(32), default="")
    kind: Mapped[str] = mapped_column(String(32), default="general")
    description: Mapped[str] = mapped_column(Text, default="")
    location_text: Mapped[str] = mapped_column(String(240), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=IncidentStatus.OPEN, index=True)
    escalation_status: Mapped[str] = mapped_column(
        String(40), default=EscalationStatus.SIMULATED_QUEUED
    )
    simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    guidance: Mapped[list] = mapped_column(JSON, default=list)
    # Live emergency connection state (transfer to a destination, or outbound
    # call joined into a conference bridge with the caller).
    connect_mode: Mapped[str] = mapped_column(String(16), default="simulated")
    connect_status: Mapped[str] = mapped_column(String(24), default="simulated")
    connect_destination: Mapped[str | None] = mapped_column(String(40), nullable=True)
    connect_call_sid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    connect_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class DirectoryContact(Base):
    """A business / support line the caller can ask ONECALL to route them to."""

    __tablename__ = "directory_contacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    display_name: Mapped[str] = mapped_column(String(180), nullable=False)
    organization: Mapped[str] = mapped_column(String(180), default="")
    department: Mapped[str] = mapped_column(String(120), default="Customer Support")
    category: Mapped[str] = mapped_column(String(40), default="business_support")
    description: Mapped[str] = mapped_column(Text, default="")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    phone_numbers: Mapped[list] = mapped_column(JSON, default=list)
    country: Mapped[str] = mapped_column(String(8), default="NG")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CallRoute(Base):
    """One request to route a caller's live call to a directory entry."""

    __tablename__ = "call_routes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    call_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    caller_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    caller_phone: Mapped[str] = mapped_column(String(40), default="")
    contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    label: Mapped[str] = mapped_column(String(180), default="")
    destinations: Mapped[list] = mapped_column(JSON, default=list)
    destination: Mapped[str | None] = mapped_column(String(40), nullable=True)
    mode: Mapped[str] = mapped_column(String(16), default="simulated")
    status: Mapped[str] = mapped_column(String(24), default="requested", index=True)
    outbound_call_sid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caller_call_sid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GovernmentService(Base):
    """A curated guide to a Nigerian government service (not an official feed).

    Used for "I need a driver's licence", "I need to renew my passport" and
    similar inquiries. Fees/documents come only from this stored record and are
    always framed as needing confirmation on the official portal.
    """

    __tablename__ = "government_services"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    agency: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="general")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    documents: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    fee_note: Mapped[str] = mapped_column(Text, default="")
    processing_note: Mapped[str] = mapped_column(Text, default="")
    official_url: Mapped[str] = mapped_column(String(240), default="")
    official_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_note: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class KnowledgeSource(Base):
    """Verified/demo information ONECALL can read or send to the caller by SMS."""

    __tablename__ = "knowledge_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="recipe")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    sms_body: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True)
    # "seed" = bundled demo content; "llm_agent" = generated by the assistant on demand.
    source: Mapped[str] = mapped_column(String(24), default="seed")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    channel: Mapped[str] = mapped_column(String(16), default="sms")
    to_address: Mapped[str] = mapped_column(String(40), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="simulated")
    provider_message_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error: Mapped[str | None] = mapped_column(String(400), nullable=True)
    booking_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    incident_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    twilio_call_sid: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    from_number: Mapped[str] = mapped_column(String(40), default="")
    to_number: Mapped[str] = mapped_column(String(40), default="")
    direction: Mapped[str] = mapped_column(String(16), default="inbound")
    status: Mapped[str] = mapped_column(String(16), default=CallStatus.IN_PROGRESS)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    call_id: Mapped[str] = mapped_column(String(36), ForeignKey("calls.id"), index=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ConversationEvent(Base):
    __tablename__ = "conversation_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # caller | agent | system | tool
    text: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SmsMessage(Base):
    """An inbound SMS sent by a caller to the ONECALL number.

    Linked to the caller's active call/conversation when one exists so the
    agent can use large information the caller texts during the call.
    """

    __tablename__ = "sms_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    from_number: Mapped[str] = mapped_column(String(40), index=True, default="")
    to_number: Mapped[str] = mapped_column(String(40), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    provider_message_sid: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    call_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    media_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_type: Mapped[str] = mapped_column(String(24), default="system")
    actor_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(40), default="")
    resource_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
