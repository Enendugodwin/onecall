"""Enumerations used across ONECALL.

Stored as plain strings in the database so the schema stays portable between
SQLite (development / tests) and PostgreSQL (production).
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATIONS = "operations"
    PROVIDER = "provider"
    CALLER = "caller"


class ServiceCategory(StrEnum):
    ROADSIDE_ASSISTANCE = "roadside_assistance"
    HOME_SERVICES = "home_services"


class ServiceType(StrEnum):
    MECHANIC = "mechanic"
    TOWING = "towing"
    ELECTRICIAN = "electrician"
    PLUMBER = "plumber"
    TECHNICIAN = "technician"


SERVICE_CATEGORY_MAP: dict[str, str] = {
    ServiceType.MECHANIC: ServiceCategory.ROADSIDE_ASSISTANCE,
    ServiceType.TOWING: ServiceCategory.ROADSIDE_ASSISTANCE,
    ServiceType.ELECTRICIAN: ServiceCategory.HOME_SERVICES,
    ServiceType.PLUMBER: ServiceCategory.HOME_SERVICES,
    ServiceType.TECHNICIAN: ServiceCategory.HOME_SERVICES,
}

SERVICE_LABELS: dict[str, str] = {
    ServiceType.MECHANIC: "roadside mechanic",
    ServiceType.TOWING: "towing and recovery",
    ServiceType.ELECTRICIAN: "electrician",
    ServiceType.PLUMBER: "plumber",
    ServiceType.TECHNICIAN: "home appliance technician",
}


class VerificationStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED = "verified"
    SUSPENDED = "suspended"
    REJECTED = "rejected"


class AccountStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class QuoteMethod(StrEnum):
    FIXED = "fixed"
    ON_ASSESSMENT = "on_assessment"


class Urgency(StrEnum):
    NORMAL = "normal"
    HIGH = "high"
    EMERGENCY = "emergency"


class ServiceRequestStatus(StrEnum):
    OPEN = "open"
    MATCHED = "matched"
    BOOKED = "booked"
    CANCELLED = "cancelled"
    ESCALATED = "escalated"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DECLINED = "declined"


class QuoteStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DECLINED = "declined"
    EXPIRED = "expired"


class BookingStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_CALLER_APPROVAL = "PENDING_CALLER_APPROVAL"
    APPROVED = "APPROVED"
    OFFERED_TO_PROVIDER = "OFFERED_TO_PROVIDER"
    PROVIDER_ACCEPTED = "PROVIDER_ACCEPTED"
    PROVIDER_EN_ROUTE = "PROVIDER_EN_ROUTE"
    PROVIDER_ARRIVED = "PROVIDER_ARRIVED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


TERMINAL_BOOKING_STATUSES: frozenset[str] = frozenset(
    {
        BookingStatus.COMPLETED,
        BookingStatus.CANCELLED,
        BookingStatus.REJECTED,
        BookingStatus.EXPIRED,
    }
)

ACTIVE_BOOKING_STATUSES: frozenset[str] = frozenset(
    {
        BookingStatus.PENDING_CALLER_APPROVAL,
        BookingStatus.APPROVED,
        BookingStatus.OFFERED_TO_PROVIDER,
        BookingStatus.PROVIDER_ACCEPTED,
        BookingStatus.PROVIDER_EN_ROUTE,
        BookingStatus.PROVIDER_ARRIVED,
        BookingStatus.IN_PROGRESS,
    }
)

BOOKING_STATUS_LABELS: dict[str, str] = {
    BookingStatus.DRAFT: "Draft",
    BookingStatus.PENDING_CALLER_APPROVAL: "Waiting for caller approval",
    BookingStatus.APPROVED: "Approved by caller",
    BookingStatus.OFFERED_TO_PROVIDER: "Offer sent - awaiting provider",
    BookingStatus.PROVIDER_ACCEPTED: "Provider accepted",
    BookingStatus.PROVIDER_EN_ROUTE: "Provider en route",
    BookingStatus.PROVIDER_ARRIVED: "Provider arrived",
    BookingStatus.IN_PROGRESS: "Service in progress",
    BookingStatus.COMPLETED: "Completed",
    BookingStatus.CANCELLED: "Cancelled",
    BookingStatus.REJECTED: "Rejected by caller",
    BookingStatus.EXPIRED: "Expired - no provider accepted",
}


class OfferStatus(StrEnum):
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class IncidentStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    CLOSED = "closed"


class EscalationStatus(StrEnum):
    SIMULATED_QUEUED = "simulated_escalation_queued"
    OPERATOR_ACKNOWLEDGED = "operator_acknowledged"
    CLOSED = "closed"


class NotificationStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"
    SIMULATED = "simulated"


class CallStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


EMERGENCY_SIMULATION_NOTICE = (
    "This is a simulated escalation for the demo; ONECALL has not contacted "
    "any emergency service."
)


# --- Emergency connection (live transfer / outbound bridge) -------------------
class EmergencyConnectMode(StrEnum):
    SIMULATED = "simulated"
    TRANSFER = "transfer"
    BRIDGE = "bridge"


class EmergencyConnectStatus(StrEnum):
    SIMULATED = "simulated"  # demo only; nobody outside ONECALL was contacted
    PENDING = "pending"  # live mode: incident created, waiting for caller location
    REQUESTED = "requested"  # voice agent requested the handoff
    DIALING = "dialing"  # transfer dial / outbound call in progress
    CONNECTED = "connected"  # responder answered and is bridged with the caller
    COMPLETED = "completed"  # the live emergency call finished
    FAILED = "failed"  # destination could not be reached
    CANCELLED = "cancelled"  # caller hung up before the call connected


CONNECT_MODE_LABELS: dict[str, str] = {
    EmergencyConnectMode.SIMULATED: "Simulated escalation",
    EmergencyConnectMode.TRANSFER: "Live call transfer",
    EmergencyConnectMode.BRIDGE: "Live callback bridge",
}

CONNECT_STATUS_LABELS: dict[str, str] = {
    EmergencyConnectStatus.SIMULATED: "Simulated — no external call",
    EmergencyConnectStatus.PENDING: "Awaiting caller location",
    EmergencyConnectStatus.REQUESTED: "Connection requested",
    EmergencyConnectStatus.DIALING: "Dialing destination",
    EmergencyConnectStatus.CONNECTED: "Connected",
    EmergencyConnectStatus.COMPLETED: "Call completed",
    EmergencyConnectStatus.FAILED: "Connection failed",
    EmergencyConnectStatus.CANCELLED: "Connection cancelled",
}

CONNECT_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        EmergencyConnectStatus.COMPLETED,
        EmergencyConnectStatus.FAILED,
        EmergencyConnectStatus.CANCELLED,
    }
)
