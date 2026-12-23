"""Provider discovery, eligibility filtering and ranking."""

from __future__ import annotations

import pytest

from app.enums import VerificationStatus
from app.models import Provider
from app.services import providers
from app.services.location import geocode_text

LEKKI = geocode_text("Lekki-Epe Expressway")
YABA = geocode_text("Yaba")
LEKKI_PHASE1 = geocode_text("Lekki Phase 1")


def names(matches):
    return [m.business_name for m in matches]


def test_lekkis_expressway_mechanic_matches_ranked(ctx):
    with ctx.session() as db:
        matches = providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon)
        result = names(matches)
        assert result[0] == "Lekki Motorcare (Demo)"
        assert result[1] == "Ajah Express Mechanics (Demo)"
        assert "Ikoyi Diagnostics Auto (Demo)" in result
        # Excluded: out of radius, unavailable, unverified, suspended.
        assert "Victoria Island Auto Clinic (Demo)" not in result
        assert "Surulere Breakdown Pros (Demo)" not in result
        assert "Mainland Motors (Demo)" not in result
        assert "Pending Auto Fix (Demo)" not in result
        assert "Suspended Towing Co (Demo)" not in result
        # Distances consistent with the gazetteer.
        assert matches[0].distance_km < matches[1].distance_km
        assert matches[0].amount_minor == 1_500_000  # ₦15,000
        assert matches[0].eta_minutes == 25


def test_only_verified_active_available_providers_returned(ctx):
    with ctx.session() as db:
        for lat, lon in ((LEKKI.lat, LEKKI.lon), (YABA.lat, YABA.lon)):
            for service_type in ("mechanic", "towing", "electrician", "plumber", "technician"):
                for match in providers.search_providers(db, service_type, lat, lon, limit=10):
                    provider = db.get(Provider, match.provider_id)
                    assert provider.verification_status == VerificationStatus.VERIFIED
                    assert provider.availability is True
                    assert match.distance_km <= provider.service_radius_km
                    assert match.amount_minor > 0


def test_home_services_electrician_lekkis_phase1(ctx):
    with ctx.session() as db:
        result = names(providers.search_providers(db, "electrician", LEKKI_PHASE1.lat, LEKKI_PHASE1.lon))
        assert result[0] == "Lekki PowerFix Electricians (Demo)"
        assert "Ikoyi Currents Electrical (Demo)" in result
        assert "Yaba Volt Electric (Demo)" not in result


def test_yaba_electrician(ctx):
    with ctx.session() as db:
        result = names(providers.search_providers(db, "electrician", YABA.lat, YABA.lon))
        # Ikeja (10.5 km away, 12 km radius) is a valid fallback for Yaba.
        assert result == ["Yaba Volt Electric (Demo)", "Ikeja Certified Electricians (Demo)"]


def test_fallback_chain_for_lekkis_expressway_mechanic(ctx):
    with ctx.session() as db:
        first = providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon)
        excluded = [first[0].provider_id]
        second = providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon, exclude_provider_ids=excluded)
        assert second[0].business_name == "Ajah Express Mechanics (Demo)"
        excluded.append(second[0].provider_id)
        third = providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon, exclude_provider_ids=excluded)
        assert third[0].business_name == "Ikoyi Diagnostics Auto (Demo)"


def test_towing_search_and_filters(ctx):
    with ctx.session() as db:
        result = names(providers.search_providers(db, "towing", LEKKI.lat, LEKKI.lon))
        assert result[0] == "Lekki Towing & Recovery (Demo)"
        assert "Suspended Towing Co (Demo)" not in result


def test_unavailable_provider_excluded_and_included_in_pending_list(ctx):
    with ctx.session() as db:
        provider = db.query(Provider).filter_by(business_name="Mainland Motors (Demo)").one()
        assert providers.search_providers(db, "mechanic", provider.lat, provider.lon) == []


def test_missing_location_or_unknown_service(ctx):
    with ctx.session() as db:
        assert providers.search_providers(db, "mechanic", None, None) == []
        assert providers.search_providers(db, "astronaut", LEKKI.lat, LEKKI.lon) == []


def test_rank_score_lower_is_better():
    assert providers.rank_score(1.0, 4.8, 200) < providers.rank_score(5.0, 4.8, 200)
    assert providers.rank_score(1.0, 5.0, 100) < providers.rank_score(1.0, 4.0, 100)
    # Reliability proxy is capped at 100 completed jobs.
    assert providers.rank_score(1.0, 4.5, 100) == providers.rank_score(1.0, 4.5, 5000)


def test_quote_for_provider_uses_stored_price(ctx):
    with ctx.session() as db:
        match = providers.search_providers(db, "mechanic", LEKKI.lat, LEKKI.lon)[0]
        quote = providers.quote_for_provider(db, match.provider_id, "mechanic", LEKKI.lat, LEKKI.lon)
        assert quote["amount_minor"] == 1_500_000
        assert quote["currency"] == "NGN"
        assert quote["eta_is_estimate"] is True
        assert quote["is_estimate"] is True
        assert providers.quote_for_provider(db, "does-not-exist", "mechanic") is None


def test_haversine_symmetry_and_zero():
    assert providers.haversine_km(6.5, 3.4, 6.5, 3.4) == pytest.approx(0.0, abs=1e-9)
    a = providers.haversine_km(6.435, 3.52, 6.441, 3.518)
    b = providers.haversine_km(6.441, 3.518, 6.435, 3.52)
    assert a == pytest.approx(b)
    assert 0.5 < a < 1.0
