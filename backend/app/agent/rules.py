"""Deterministic language rules: emergency detection, intent classification,
and yes/no detection.

These rules never depend on an LLM. Emergency detection runs before the LLM on
every caller turn, and the LLM's output is guarded against unsafe claims.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..enums import EMERGENCY_SIMULATION_NOTICE, ServiceCategory, SERVICE_CATEGORY_MAP, ServiceType

# ---------------------------------------------------------------------------
# Emergency detection
# ---------------------------------------------------------------------------

OFFICIAL_EMERGENCY_NUMBER = "112"  # Nigeria's national emergency number

_EMERGENCY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "medical",
        (
            "difficulty breathing",
            "difficulties breathing",
            "hard to breathe",
            "hard time breathing",
            "can't breathe",
            "cant breathe",
            "cannot breathe",
            "not breathing",
            "stopped breathing",
            "struggling to breathe",
            "gasping for air",
            "chest pain",
            "chest is tight",
            "heart attack",
            "having a stroke",
            "stroke",
            "unconscious",
            "unresponsive",
            "not responding",
            "passed out",
            "fainted",
            "seizure",
            "having a fit",
            "convulsing",
            "choking",
            "severe bleeding",
            "bleeding heavily",
            "bleeding a lot",
            "overdosed",
            "overdose",
            "poisoned",
            "swallowed poison",
            "collapsed",
            "no pulse",
            "stopped breathing",
            "allergic reaction",
            "anaphylaxis",
            "in labour",
            "in labor",
            "about to give birth",
        ),
    ),
    (
        "fire",
        (
            "on fire",
            "house is burning",
            "building is burning",
            "building is on fire",
            "fire outbreak",
            "smoke coming out",
            "smoke is coming",
            "gas leak",
            "gas explosion",
            "explosion",
        ),
    ),
    (
        "accident",
        (
            "car accident",
            "road accident",
            "road traffic accident",
            "hit by a car",
            "knocked down",
            "overturned",
            "car crash",
            "had a crash",
            "bad crash",
            "accident on the",
            "accident at",
            "someone was hit",
        ),
    ),
    (
        "safety",
        (
            "being attacked",
            "someone is attacking",
            "attacking me",
            "armed robbery",
            "robbers are",
            "being robbed",
            "kidnapping",
            "kidnapped",
            "being kidnapped",
            "someone is following me",
            "threatening me",
            "with a gun",
            "with a knife",
            "he has a gun",
            "he has a knife",
            "they have a gun",
            "they have a knife",
            "domestic violence",
            "my husband is beating",
            "my wife is beating",
            "someone is beating",
        ),
    ),
    (
        "rescue",
        (
            "drowning",
            "is drowning",
            "trapped inside",
            "trapped under",
            "fell into the water",
            "fell into a pit",
            "electrocuted",
            "building collapsed",
            "collapsed building",
            "stuck in the lift",
            "stuck in an elevator",
        ),
    ),
]


@dataclass(frozen=True)
class EmergencySignal:
    emergency: bool
    kind: str = "general"
    matched: tuple[str, ...] = field(default_factory=tuple)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _contains_phrase(text: str, phrase: str) -> bool:
    # Pad with spaces so word-boundary matches work for short tokens.
    pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None


def detect_emergency(text: str) -> EmergencySignal:
    normalized = _normalize(text)
    if not normalized:
        return EmergencySignal(False)
    for kind, phrases in _EMERGENCY_RULES:
        matched = tuple(p for p in phrases if _contains_phrase(normalized, p))
        if matched:
            return EmergencySignal(True, kind, matched)
    return EmergencySignal(False)


_EMERGENCY_GUIDANCE: dict[str, list[str]] = {
    "medical": [
        f"Call {OFFICIAL_EMERGENCY_NUMBER} or your local emergency number right now and stay on the line with them.",
        "Keep the person still and monitor their breathing. If they stop breathing and you are trained, start CPR.",
        "Do not give them anything to eat, drink, or take.",
    ],
    "fire": [
        f"Get everyone out of the building now and stay well away. Call {OFFICIAL_EMERGENCY_NUMBER} or the fire service.",
        "Do not go back inside for belongings.",
    ],
    "accident": [
        f"If anyone is injured or in danger, call {OFFICIAL_EMERGENCY_NUMBER} right now.",
        "Move to a safe place away from traffic only if you can do so safely.",
    ],
    "safety": [
        f"Call {OFFICIAL_EMERGENCY_NUMBER} or the police right now if you can do so safely.",
        "Move to a safe place and make noise to attract attention if you are able.",
    ],
    "rescue": [
        f"Call {OFFICIAL_EMERGENCY_NUMBER} right now and keep away from the danger.",
        "Do not put yourself in danger trying to help; wait for trained rescuers.",
    ],
    "general": [
        f"Call {OFFICIAL_EMERGENCY_NUMBER} or your local emergency number right now.",
        "Move to a safe place if you can do so safely.",
    ],
}


def emergency_guidance(kind: str) -> list[str]:
    """Return short, approved, non-diagnostic safety guidance lines."""
    return list(_EMERGENCY_GUIDANCE.get(kind, _EMERGENCY_GUIDANCE["general"]))


# ---------------------------------------------------------------------------
# Service intent classification
# ---------------------------------------------------------------------------
# Order matters when several service keywords appear: towing wins over
# "my car broke down" because it is more specific.
_SERVICE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        ServiceType.TOWING,
        (
            "tow truck",
            "towing",
            "tow my car",
            "tow it",
            "needs a tow",
            "need a tow",
            "vehicle recovery",
            "recover my car",
            "recovery truck",
        ),
    ),
    (
        ServiceType.ELECTRICIAN,
        (
            "electrician",
            "electrical",
            "wiring",
            "no power",
            "power is out",
            "power outage",
            "socket",
            "breaker",
            "sparking",
            "sparks",
            "light switch",
            "fuse box",
        ),
    ),
    (
        ServiceType.PLUMBER,
        (
            "plumber",
            "plumbing",
            "leaking pipe",
            "pipe leak",
            "pipe is leaking",
            "water leak",
            "burst pipe",
            "blocked drain",
            "blocked toilet",
            "toilet is blocked",
            "leaking tap",
            "leaking sink",
            "water is leaking",
        ),
    ),
    (
        ServiceType.TECHNICIAN,
        (
            "technician",
            "air conditioner",
            "air-conditioner",
            "air conditioning",
            "my ac",
            "the ac",
            "fridge",
            "refrigerator",
            "washing machine",
            "appliance",
            "microwave",
            "generator",
        ),
    ),
    (
        ServiceType.MECHANIC,
        (
            "mechanic",
            "broke down",
            "breakdown",
            "won't start",
            "wont start",
            "will not start",
            "flat tyre",
            "flat tire",
            "flat battery",
            "battery is dead",
            "dead battery",
            "engine",
            "my car",
            "car is",
            "vehicle is",
            "car won't",
            "car wont",
            "smoking",
            "overheating",
            "radiator",
        ),
    ),
]

_INFO_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "clinic",
        (
            "clinic",
            "doctor",
            "hospital",
            "appointment",
            "medical appointment",
            "health centre",
            "health center",
            "pharmacy",
        ),
    ),
]

# Words that signal the caller is *correcting* something rather than adding to it.
CORRECTION_MARKERS = ("actually", "no,", "no ", "sorry", "i meant", "i mean", "correction", "instead")


def detect_services(text: str) -> list[str]:
    """Return service types mentioned in ``text``, most specific rule first.

    Towing outranks "my car broke down" because it is the more specific need.
    """
    normalized = _normalize(text)
    found: list[str] = []
    for service_type, keywords in _SERVICE_KEYWORDS:
        if any(_contains_phrase(normalized, k) for k in keywords):
            found.append(str(service_type))
    return found


def detect_info_intents(text: str) -> list[str]:
    normalized = _normalize(text)
    return [
        intent
        for intent, keywords in _INFO_KEYWORDS
        if any(_contains_phrase(normalized, k) for k in keywords)
    ]


def is_question(text: str) -> bool:
    normalized = _normalize(text)
    return normalized.endswith("?") or normalized.split(" ")[0] in {
        "what",
        "where",
        "when",
        "who",
        "how",
        "which",
        "is",
        "are",
        "can",
        "do",
        "does",
        "did",
        "will",
    }


@dataclass
class ClassifiedIntent:
    services: list[str]
    category: str | None
    service_type: str | None
    info_intents: list[str]
    urgency: str = "normal"

    def to_dict(self) -> dict:
        return {
            "services": self.services,
            "category": self.category,
            "service_type": self.service_type,
            "info_intents": self.info_intents,
            "urgency": self.urgency,
        }


def classify_request(text: str) -> ClassifiedIntent:
    emergency = detect_emergency(text)
    services = detect_services(text)
    info_intents = detect_info_intents(text)
    primary = services[0] if services else None
    category = SERVICE_CATEGORY_MAP.get(primary) if primary else None
    # "clinic" / doctor words should not be mistaken for a home-service request
    if primary in (ServiceType.MECHANIC,) and info_intents and "clinic" in info_intents:
        # e.g. "my car broke down near a clinic" keeps both; fine.
        pass
    return ClassifiedIntent(
        services=services,
        category=category,
        service_type=primary,
        info_intents=info_intents,
        urgency="emergency" if emergency.emergency else "normal",
    )


# ---------------------------------------------------------------------------
# Yes / no detection
# ---------------------------------------------------------------------------

_AFFIRMATIVE_PHRASES = (
    "yes",
    "yeah",
    "yep",
    "yup",
    "ya",
    "sure",
    "ok",
    "okay",
    "alright",
    "all right",
    "correct",
    "right",
    "confirmed",
    "confirm",
    "affirmative",
    "absolutely",
    "definitely",
    "please do",
    "go ahead",
    "book it",
    "send it",
    "do it",
    "that's right",
    "thats right",
    "that is right",
    "that's correct",
    "sounds good",
    "fine",
)

_NEGATIVE_PHRASES = (
    "no",
    "nope",
    "nah",
    "not now",
    "not really",
    "negative",
    "cancel",
    "don't",
    "dont",
    "do not",
    "not right",
    "that's wrong",
    "thats wrong",
    "wrong",
    "never mind",
    "nevermind",
    "not correct",
    "hold on",
    "wait",
)


def _first_match(normalized: str, phrases: tuple[str, ...]) -> bool:
    for phrase in phrases:
        if normalized == phrase:
            return True
        if normalized.startswith(phrase + " ") or normalized.startswith(phrase + ",") or normalized.startswith(phrase + "."):
            return True
    return False


def is_affirmative(text: str) -> bool:
    normalized = _normalize(text).strip(" .!?")
    if not normalized:
        return False
    # "yes, please do" -> first phrase matches.
    return _first_match(normalized, _AFFIRMATIVE_PHRASES) and not is_negative(normalized)


def is_negative(text: str) -> bool:
    normalized = _normalize(text).strip(" .!?")
    if not normalized:
        return False
    return _first_match(normalized, _NEGATIVE_PHRASES)


def has_correction_marker(text: str) -> bool:
    normalized = " " + _normalize(text) + " "
    return any(marker.strip() and marker in normalized for marker in CORRECTION_MARKERS)


TRUTHFUL_ACCEPTANCE_HINT = (
    "Never claim a provider accepted, is on the way, or arrived unless the tool "
    "result confirms that status."
)

__all__ = [
    "CORRECTION_MARKERS",
    "ClassifiedIntent",
    "EMERGENCY_SIMULATION_NOTICE",
    "EmergencySignal",
    "OFFICIAL_EMERGENCY_NUMBER",
    "classify_request",
    "detect_emergency",
    "detect_info_intents",
    "detect_services",
    "emergency_guidance",
    "has_correction_marker",
    "is_affirmative",
    "is_negative",
    "is_question",
]
