"""Location capture and geocoding against a small Lagos gazetteer.

A production deployment would replace this with a real geocoder / PostGIS
address database. For the hackathon the gazetteer gives deterministic,
offline-testable resolution for the demo areas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    aliases: tuple[str, ...]


GAZETTEER: tuple[Place, ...] = (
    Place(
        "Lekki-Epe Expressway, Lagos",
        6.4350,
        3.5200,
        ("lekki-epe expressway", "lekki epe expressway", "lekki-epé expressway", "expressway", "lekki expressway"),
    ),
    Place("Lekki Phase 1, Lagos", 6.4478, 3.4720, ("lekki phase 1", "lekki phase one", "lekki phase1", "lekki")),
    Place("Victoria Island, Lagos", 6.4281, 3.4219, ("victoria island", "v.i", "vi island", "victoria islands")),
    Place("Ikoyi, Lagos", 6.4541, 3.4340, ("ikoyi",)),
    Place("Ajah, Lagos", 6.4667, 3.5667, ("ajah",)),
    Place("Sangotedo, Lagos", 6.4600, 3.5900, ("sangotedo",)),
    Place("Oniru, Lagos", 6.4300, 3.4500, ("oniru", "victoria island annex")),
    Place("Yaba, Lagos", 6.5095, 3.3711, ("yaba", "yaba tech", "sabo yaba")),
    Place("Surulere, Lagos", 6.5000, 3.3580, ("surulere", "suru lere")),
    Place("Ikeja, Lagos", 6.6018, 3.3515, ("ikeja", "computer village", "allen avenue")),
    Place("Maryland, Lagos", 6.5710, 3.3660, ("maryland",)),
    Place("Gbagada, Lagos", 6.5560, 3.3860, ("gbagada",)),
    Place("Ogba, Lagos", 6.5900, 3.3600, ("ogba",)),
    Place("Agege, Lagos", 6.6150, 3.3230, ("agege",)),
    Place("Lagos Island, Lagos", 6.4550, 3.3940, ("lagos island", "marina", "cms")),
    Place("Apapa, Lagos", 6.4480, 3.3590, ("apapa",)),
    Place("Festac, Lagos", 6.4660, 3.2830, ("festac", "festac town")),
    Place("Lekki Toll Gate", 6.4380, 3.4780, ("lekki toll gate", "toll gate")),
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


@dataclass(frozen=True)
class GeocodeResult:
    location_text: str
    lat: float
    lon: float


def geocode_text(text: str) -> GeocodeResult | None:
    """Resolve a free-text location to the gazetteer.

    Longest alias match wins so that "Lekki-Epe Expressway" beats "Lekki".
    """
    normalized = _normalize(text)
    if not normalized:
        return None
    best: tuple[int, Place] | None = None
    for place in GAZETTEER:
        for alias in place.aliases:
            pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
            if re.search(pattern, normalized):
                score = len(alias)
                if best is None or score > best[0]:
                    best = (score, place)
    if best is None:
        return None
    place = best[1]
    return GeocodeResult(place.name, place.lat, place.lon)


def extract_safety_affirmation(text: str) -> bool | None:
    """Return True/False if the utterance clearly says whether the caller is safe."""
    normalized = _normalize(text).strip(" .!?")
    if not normalized:
        return None
    unsafe_markers = (
        "not safe",
        "unsafe",
        "in traffic",
        "in the road",
        "on the road",
        "in danger",
        "no i'm not",
        "no im not",
        "no, i'm not",
        "no im not safe",
    )
    if any(m in normalized for m in unsafe_markers):
        return False
    safe_markers = (
        "i'm safe",
        "im safe",
        "i am safe",
        "safe",
        "i'm off the road",
        "im off the road",
        "off the road",
        "i'm on the side",
        "im on the side",
        "on the shoulder",
        "i'm out of traffic",
    )
    if any(m in normalized for m in safe_markers):
        return True
    if normalized.startswith("yes"):
        return True
    return None
