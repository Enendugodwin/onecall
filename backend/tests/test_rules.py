"""Unit tests for deterministic language rules and location capture."""

from __future__ import annotations

import pytest

from app.agent import rules
from app.services.location import extract_safety_affirmation, geocode_text


# ---------------------------------------------------------------------------
# Emergency detection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected_kind",
    [
        ("My father is having difficulty breathing", "medical"),
        ("Someone is not breathing, please help", "medical"),
        ("My baby is having a seizure", "medical"),
        ("He has chest pain and passed out", "medical"),
        ("The kitchen is on fire", "fire"),
        ("There's been a car accident on the expressway and someone is injured", "accident"),
        ("I'm being attacked, someone is attacking me", "safety"),
        ("A child is drowning in the pool", "rescue"),
        ("My generator sparked and someone was electrocuted", "rescue"),
    ],
)
def test_emergency_phrases_detected(text, expected_kind):
    signal = rules.detect_emergency(text)
    assert signal.emergency is True
    assert signal.kind == expected_kind


@pytest.mark.parametrize(
    "text",
    [
        "My car just broke down around Lekki-Epe Expressway.",
        "My car won't start and the battery is dead.",
        "I need an electrician today, my socket is sparking.",
        "My kitchen tap is leaking.",
        "I need someone to help me with my fridge.",
        "The plumber is coming tomorrow.",
        "I want to book a mechanic for a flat tyre.",
        "My generator is not working.",
    ],
)
def test_non_emergency_texts_not_flagged(text):
    assert rules.detect_emergency(text).emergency is False


def test_emergency_guidance_is_safe_and_mentions_official_number():
    for kind in ("medical", "fire", "accident", "safety", "rescue", "general", "unknown-kind"):
        guidance = rules.emergency_guidance(kind)
        assert guidance, kind
        assert any("112" in line for line in guidance)
        joined = " ".join(guidance).lower()
        # Never diagnose or promise dispatch.
        assert "dispatched" not in joined
        assert "you have" not in joined


def test_emergency_guidance_copies_are_independent():
    first = rules.emergency_guidance("medical")
    first.append("mutated")
    assert "mutated" not in rules.emergency_guidance("medical")


# ---------------------------------------------------------------------------
# Service classification
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("My car broke down on Lekki-Epe Expressway", "mechanic"),
        ("My car won't start", "mechanic"),
        ("I need a tow truck for my car", "towing"),
        ("My car broke down and I need towing", "towing"),
        ("I need an electrician, my socket is sparking", "electrician"),
        ("My kitchen pipe is leaking, I need a plumber", "plumber"),
        ("My air conditioner is not cooling, I need a technician", "technician"),
    ],
)
def test_service_classification(text, expected):
    classified = rules.classify_request(text)
    assert classified.service_type == expected


def test_multi_intent_detection():
    classified = rules.classify_request(
        "I need an electrician today, and I also want to know where I can get a nearby clinic appointment."
    )
    assert "electrician" in classified.services
    assert "clinic" in classified.info_intents
    assert classified.service_type == "electrician"


def test_affirmative_and_negative_detection():
    for text in ("yes", "Yes, please.", "yeah", "go ahead", "book it", "that's right", "OK"):
        assert rules.is_affirmative(text), text
    for text in ("no", "No thanks", "not now", "cancel", "don't do that", "wrong"):
        assert rules.is_negative(text), text
    assert not rules.is_affirmative("no")
    assert not rules.is_affirmative("maybe later")
    assert not rules.is_negative("yes")


def test_safety_affirmation():
    assert extract_safety_affirmation("Yes, I'm safe") is True
    assert extract_safety_affirmation("I'm on the shoulder, off the road") is True
    assert extract_safety_affirmation("No, I'm not safe, I'm in traffic") is False
    assert extract_safety_affirmation("my car is broken") is None


# ---------------------------------------------------------------------------
# Location capture
# ---------------------------------------------------------------------------
def test_geocode_prefers_longest_alias():
    expressway = geocode_text("My car broke down around Lekki-Epe Expressway")
    assert expressway is not None
    assert expressway.location_text == "Lekki-Epe Expressway, Lagos"
    lekki = geocode_text("I'm at Lekki Phase 1")
    assert lekki is not None
    assert lekki.location_text == "Lekki Phase 1, Lagos"
    yaba = geocode_text("around yaba")
    assert yaba is not None and yaba.location_text == "Yaba, Lagos"


def test_geocode_unknown_returns_none():
    assert geocode_text("somewhere near the big tree") is None
    assert geocode_text("") is None
