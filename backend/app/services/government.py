"""Government service guides: lookup, serialisation and checklist SMS.

All content comes from the stored ``government_services`` records (curated
public-service guides, not an official government feed). The backend never
invents fees, documents or steps; every SMS and reply tells the caller to
confirm details on the official portal.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Caller, GovernmentService, Notification
from . import notifications as notif
from .notifications import NotificationSender

MAX_CHECKLIST_SMS_LENGTH = 600
GOVERNMENT_DISCLAIMER = (
    "ONECALL shares curated public-service guides, not official government decisions. "
    "Requirements, fees and steps can change — always confirm on the official portal."
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _contains(normalized: str, phrase: str) -> bool:
    phrase = _normalize(phrase)
    if not phrase:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", normalized) is not None


def score_service(service: GovernmentService, text: str) -> int:
    normalized = _normalize(text)
    if not normalized:
        return 0
    score = 0
    for alias in service.aliases or []:
        alias_norm = _normalize(str(alias))
        if _contains(normalized, alias_norm):
            # Multi-word aliases (e.g. "renew my passport") beat generic ones ("passport").
            score += max(2, len(alias_norm.split()) * 2)
    if service.name and _contains(normalized, service.name):
        score += 5
    if service.agency and _contains(normalized, service.agency):
        score += 3
    return score


def serialize_service(service: GovernmentService) -> dict[str, Any]:
    return {
        "id": service.id,
        "slug": service.slug,
        "name": service.name,
        "agency": service.agency,
        "category": service.category,
        "aliases": list(service.aliases or []),
        "summary": service.summary,
        "documents": list(service.documents or []),
        "steps": list(service.steps or []),
        "fee_note": service.fee_note,
        "processing_note": service.processing_note,
        "official_url": service.official_url,
        "official_phone": service.official_phone,
        "source_note": service.source_note or GOVERNMENT_DISCLAIMER,
        "active": service.active,
    }


def find_services(
    db: Session, query: str, *, limit: int = 3, active_only: bool = True
) -> list[dict[str, Any]]:
    normalized = _normalize(query)
    if not normalized:
        return []
    statement = select(GovernmentService)
    if active_only:
        statement = statement.where(GovernmentService.active.is_(True))
    scored: list[tuple[int, GovernmentService]] = []
    for service in db.execute(statement).scalars().all():
        score = score_service(service, normalized)
        if score > 0:
            scored.append((score, service))
    scored.sort(key=lambda item: (-item[0], item[1].name))
    results: list[dict[str, Any]] = []
    for score, service in scored[:limit]:
        data = serialize_service(service)
        data["score"] = score
        results.append(data)
    return results


def get_service(db: Session, service_id: str) -> GovernmentService | None:
    service = db.get(GovernmentService, service_id)
    if service is not None:
        return service
    return db.execute(
        select(GovernmentService).where(GovernmentService.slug == service_id)
    ).scalar_one_or_none()


def list_services(db: Session, *, active_only: bool = True) -> list[GovernmentService]:
    statement = select(GovernmentService).order_by(GovernmentService.name.asc())
    if active_only:
        statement = statement.where(GovernmentService.active.is_(True))
    return list(db.execute(statement).scalars().all())


# ---------------------------------------------------------------------------
# Checklist SMS
# ---------------------------------------------------------------------------
def build_checklist_sms(service: GovernmentService) -> str:
    """Compose a bounded SMS with the documents, first steps and official portal."""
    documents = [str(d) for d in (service.documents or [])]
    steps = [str(s) for s in (service.steps or [])]
    url = service.official_url or "the agency's official website"
    header = f"[ONECALL guide] {service.name} ({service.agency})."

    def compose(max_docs: int, max_steps: int) -> str:
        docs_text = "; ".join(documents[:max_docs]) or "see official portal"
        steps_text = " ".join(f"{i}) {s}" for i, s in enumerate(steps[:max_steps], 1))
        body = f"{header} Documents: {docs_text}."
        if steps_text:
            body += f" Steps: {steps_text}"
        body += f" Official portal: {url}. Confirm details on the official portal."
        return body

    for max_docs, max_steps in ((4, 4), (3, 3), (2, 3), (2, 2), (1, 2), (1, 1), (1, 0)):
        text = compose(max_docs, max_steps)
        if len(text) <= MAX_CHECKLIST_SMS_LENGTH:
            return text

    # Extreme fallback: keep the header and the official URL, trim the middle.
    tail = f" Official portal: {url}. Confirm details on the official portal."
    budget = max(0, MAX_CHECKLIST_SMS_LENGTH - len(header) - len(tail) - 1)
    return f"{header} {documents[0][:budget].rstrip()}…{tail}"[:MAX_CHECKLIST_SMS_LENGTH]


def send_checklist_sms(
    db: Session, sender: NotificationSender, *, caller: Caller | None, service: GovernmentService
) -> Notification:
    return notif.send_notification(
        db,
        sender,
        to=caller.phone if caller is not None else "",
        body=build_checklist_sms(service),
        channel="sms",
    )
