"""Provider management and geographic discovery.

On PostgreSQL the radius filter and distance use PostGIS
(``ST_DistanceSphere`` / ``ST_MakePoint``); on SQLite (development / tests) the
same ranking is computed in Python with the haversine formula. Only verified,
active and currently available providers are ever returned.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import Float, func, select
from sqlalchemy.orm import Session

from ..enums import AccountStatus, SERVICE_CATEGORY_MAP, VerificationStatus
from ..models import Provider, ProviderService

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def rank_score(distance_km: float, rating: float, completed_jobs: int) -> float:
    """Lower is better: closeness, rating, and a capped reliability proxy."""
    return distance_km + (5.0 - rating) * 3.0 - min(completed_jobs, 100) / 100.0


@dataclass
class ProviderMatch:
    provider_id: str
    business_name: str
    service_type: str
    distance_km: float
    rating: float
    completed_jobs: int
    amount_minor: int
    currency: str
    eta_minutes: int
    quote_method: str
    description: str
    score: float
    verification_label: str
    is_demo: bool
    lat: float
    lon: float
    service_radius_km: float
    contact_phone: str = ""

    def public_dict(self) -> dict:
        return {
            "provider_id": self.provider_id,
            "business_name": self.business_name,
            "service_type": self.service_type,
            "distance_km": round(self.distance_km, 2),
            "rating": self.rating,
            "completed_jobs": self.completed_jobs,
            "amount_minor": self.amount_minor,
            "currency": self.currency,
            "eta_minutes": self.eta_minutes,
            "quote_method": self.quote_method,
            "description": self.description,
            "score": round(self.score, 3),
            "verification_label": self.verification_label,
            "is_demo": self.is_demo,
        }


def _row_to_match(provider: Provider, service: ProviderService, distance_km: float) -> ProviderMatch:
    score = rank_score(distance_km, provider.rating, provider.completed_jobs)
    return ProviderMatch(
        provider_id=provider.id,
        business_name=provider.business_name,
        service_type=service.service_type,
        distance_km=distance_km,
        rating=provider.rating,
        completed_jobs=provider.completed_jobs,
        amount_minor=service.base_price_minor,
        currency=service.currency,
        eta_minutes=service.default_eta_minutes,
        quote_method=service.quote_method,
        description=service.description or provider.description,
        score=score,
        verification_label=provider.verification_label,
        is_demo=provider.is_demo,
        lat=provider.lat,
        lon=provider.lon,
        service_radius_km=provider.service_radius_km,
        contact_phone=provider.contact_phone,
    )


def search_providers(
    db: Session,
    service_type: str,
    lat: float | None,
    lon: float | None,
    *,
    limit: int = 5,
    exclude_provider_ids: Iterable[str] = (),
) -> list[ProviderMatch]:
    """Return available, verified providers serving ``(lat, lon)``, best first."""
    if lat is None or lon is None:
        return []
    exclude = {pid for pid in exclude_provider_ids if pid}
    dialect = db.get_bind().dialect.name

    base_filters = [
        ProviderService.service_type == service_type,
        Provider.verification_status == VerificationStatus.VERIFIED,
        Provider.account_status == AccountStatus.ACTIVE,
        Provider.availability.is_(True),
    ]
    if exclude:
        base_filters.append(Provider.id.not_in(exclude))

    rows: list[tuple[Provider, ProviderService, float]] = []

    if dialect == "postgresql":
        # PostGIS distance query (meters -> km) on geometry points with SRID 4326.
        point = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
        provider_point = func.ST_SetSRID(func.ST_MakePoint(Provider.lon, Provider.lat), 4326)
        distance_km_expr = (
            func.ST_DistanceSphere(provider_point, point) / 1000.0
        ).cast(Float)
        statement = (
            select(Provider, ProviderService, distance_km_expr.label("distance_km"))
            .join(ProviderService, ProviderService.provider_id == Provider.id)
            .where(*base_filters)
            .where(
                func.ST_DistanceSphere(provider_point, point)
                <= Provider.service_radius_km * 1000.0
            )
            .order_by(distance_km_expr.asc())
            .limit(limit * 4)
        )
        for provider, service, distance_km in db.execute(statement).all():
            rows.append((provider, service, float(distance_km)))
    else:
        statement = (
            select(Provider, ProviderService)
            .join(ProviderService, ProviderService.provider_id == Provider.id)
            .where(*base_filters)
        )
        for provider, service in db.execute(statement).all():
            distance_km = haversine_km(lat, lon, provider.lat, provider.lon)
            if distance_km <= provider.service_radius_km:
                rows.append((provider, service, distance_km))

    matches: list[ProviderMatch] = []
    for provider, service, distance_km in rows:
        if distance_km > provider.service_radius_km:
            continue
        matches.append(_row_to_match(provider, service, distance_km))

    matches.sort(key=lambda m: (m.score, m.distance_km, m.business_name))
    return matches[:limit]


def get_provider(db: Session, provider_id: str) -> Provider | None:
    return db.get(Provider, provider_id)


def get_provider_service(db: Session, provider_id: str, service_type: str) -> ProviderService | None:
    statement = select(ProviderService).where(
        ProviderService.provider_id == provider_id,
        ProviderService.service_type == service_type,
    )
    return db.execute(statement).scalar_one_or_none()


def quote_for_provider(
    db: Session, provider_id: str, service_type: str, lat: float | None = None, lon: float | None = None
) -> dict | None:
    """Return stored pricing for a provider's service (never invented)."""
    provider = db.get(Provider, provider_id)
    if provider is None:
        return None
    service = get_provider_service(db, provider_id, service_type)
    if service is None:
        return None
    distance_km = None
    if lat is not None and lon is not None:
        distance_km = haversine_km(lat, lon, provider.lat, provider.lon)
    return {
        "provider_id": provider.id,
        "business_name": provider.business_name,
        "service_type": service.service_type,
        "amount_minor": service.base_price_minor,
        "currency": service.currency,
        "quote_method": service.quote_method,
        "eta_minutes": service.default_eta_minutes,
        "is_estimate": True,
        "eta_is_estimate": True,
        "distance_km": round(distance_km, 2) if distance_km is not None else None,
        "verification_label": provider.verification_label,
        "is_demo": provider.is_demo,
        "available": bool(
            provider.availability
            and provider.verification_status == VerificationStatus.VERIFIED
            and provider.account_status == AccountStatus.ACTIVE
        ),
        "note": (
            "Indicative price only; final price confirmed by the provider."
            if service.quote_method == "on_assessment"
            else "Stored demo price for this provider."
        ),
    }


def provider_to_dict(provider: Provider) -> dict:
    return {
        "id": provider.id,
        "business_name": provider.business_name,
        "description": provider.description,
        "category": provider.category,
        "contact_phone": provider.contact_phone,
        "contact_email": provider.contact_email,
        "address": provider.address,
        "lat": provider.lat,
        "lon": provider.lon,
        "service_radius_km": provider.service_radius_km,
        "verification_status": provider.verification_status,
        "verification_label": provider.verification_label,
        "account_status": provider.account_status,
        "availability": provider.availability,
        "available_since": provider.available_since,
        "rating": provider.rating,
        "completed_jobs": provider.completed_jobs,
        "is_demo": provider.is_demo,
        "services": [
            {
                "service_type": s.service_type,
                "description": s.description,
                "base_price_minor": s.base_price_minor,
                "currency": s.currency,
                "quote_method": s.quote_method,
                "default_eta_minutes": s.default_eta_minutes,
            }
            for s in provider.services
        ],
    }


def provider_public_dict(provider: Provider) -> dict:
    """Caller-facing view: no private contact or account details."""
    return {
        "id": provider.id,
        "business_name": provider.business_name,
        "category": provider.category,
        "address": provider.address,
        "rating": provider.rating,
        "completed_jobs": provider.completed_jobs,
        "verification_label": provider.verification_label,
        "is_demo": provider.is_demo,
        "services": [
            {
                "service_type": s.service_type,
                "base_price_minor": s.base_price_minor,
                "currency": s.currency,
                "quote_method": s.quote_method,
                "default_eta_minutes": s.default_eta_minutes,
            }
            for s in provider.services
        ],
    }


__all__ = [
    "ProviderMatch",
    "SERVICE_CATEGORY_MAP",
    "get_provider",
    "get_provider_service",
    "haversine_km",
    "provider_public_dict",
    "provider_to_dict",
    "quote_for_provider",
    "rank_score",
    "search_providers",
]
