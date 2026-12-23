"""Knowledge library: recipes and practical information ONECALL can send by SMS.

Only stored entries are used — the agent never invents ingredients or facts.
All seeded entries are demonstration data and are labelled as such in the SMS.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Caller, KnowledgeSource, Notification
from . import notifications as notif
from .notifications import NotificationSender

MAX_SMS_LENGTH = 600


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _contains(normalized: str, phrase: str) -> bool:
    phrase = _normalize(phrase)
    if not phrase:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", normalized) is not None


def score_knowledge(entry: KnowledgeSource, text: str) -> int:
    normalized = _normalize(text)
    if not normalized:
        return 0
    score = 0
    for keyword in entry.keywords or []:
        if _contains(normalized, str(keyword)):
            score += max(2, len(_normalize(str(keyword)).split()) * 2)
    if entry.title and _contains(normalized, entry.title):
        score += 4
    if entry.slug and _contains(normalized, entry.slug.replace("-", " ")):
        score += 3
    return score


def serialize_knowledge(entry: KnowledgeSource) -> dict[str, Any]:
    return {
        "id": entry.id,
        "slug": entry.slug,
        "title": entry.title,
        "category": entry.category,
        "keywords": list(entry.keywords or []),
        "summary": entry.summary,
        "sms_body": entry.sms_body,
        "is_demo": entry.is_demo,
        "active": entry.active,
    }


def lookup_knowledge(db: Session, query: str) -> dict[str, Any]:
    """Return the best matching active entry (if any) and the full candidate list."""
    entries = list(
        db.execute(select(KnowledgeSource).where(KnowledgeSource.active.is_(True)).order_by(KnowledgeSource.title)).scalars().all()
    )
    normalized = _normalize(query)
    scored = sorted(
        ((score_knowledge(entry, normalized), entry) for entry in entries),
        key=lambda item: (-item[0], item[1].title),
    )
    matched = scored[0][1] if scored and scored[0][0] > 0 else None
    candidates = [entry for entry in entries if entry.category == "recipe"] or entries
    return {"matched": matched, "score": scored[0][0] if scored else 0, "candidates": candidates}


def build_sms_body(entry: KnowledgeSource) -> str:
    body = entry.sms_body.strip()
    if entry.is_demo and "demo" not in body.lower()[:70]:
        body = "[ONECALL demo info] " + body
    return body[:MAX_SMS_LENGTH]


def send_knowledge_sms(
    db: Session, sender: NotificationSender, *, caller: Caller | None, entry: KnowledgeSource
) -> Notification:
    return notif.send_notification(
        db,
        sender,
        to=caller.phone if caller is not None else "",
        body=build_sms_body(entry),
        channel="sms",
    )
