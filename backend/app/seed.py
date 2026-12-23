"""Seed a clearly-labelled Lagos demo environment.

All providers, prices and accounts here are FICTIONAL demonstration data.
Run with:  python -m app.seed
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import make_engine, make_session_factory
from .enums import (
    AccountStatus,
    Role,
    SERVICE_CATEGORY_MAP,
    VerificationStatus,
)
from .models import Base, Provider, ProviderService, User
from .security import hash_password

logger = logging.getLogger("onecall.seed")


def _demo_provider(
    *,
    login: str,
    business_name: str,
    service_type: str,
    lat: float,
    lon: float,
    radius_km: float,
    price_minor: int,
    eta_minutes: int,
    rating: float,
    completed_jobs: int,
    address: str,
    description: str,
    quote_method: str = "fixed",
    available: bool = True,
    verification: VerificationStatus = VerificationStatus.VERIFIED,
    account_status: AccountStatus = AccountStatus.ACTIVE,
    phone_suffix: str = "0100",
) -> dict:
    label = {
        VerificationStatus.VERIFIED: "DEMO VERIFIED",
        VerificationStatus.PENDING_VERIFICATION: "DEMO - PENDING VERIFICATION",
        VerificationStatus.SUSPENDED: "DEMO - SUSPENDED",
        VerificationStatus.REJECTED: "DEMO - REJECTED",
    }[verification]
    return {
        "login": login,
        "business_name": business_name,
        "category": SERVICE_CATEGORY_MAP[service_type],
        "service_type": service_type,
        "lat": lat,
        "lon": lon,
        "radius_km": radius_km,
        "price_minor": price_minor,
        "eta_minutes": eta_minutes,
        "rating": rating,
        "completed_jobs": completed_jobs,
        "address": address,
        "description": description,
        "quote_method": quote_method,
        "available": available,
        "verification": verification,
        "account_status": account_status,
        "phone": f"+234-800-000-{phone_suffix}",
        "label": label,
    }


DEMO_PROVIDERS: list[dict] = [
    # --- Roadside: mechanics ------------------------------------------------
    _demo_provider(login="lekki.motorcare", business_name="Lekki Motorcare (Demo)", service_type="mechanic",
                   lat=6.4410, lon=3.5180, radius_km=12, price_minor=1500000, eta_minutes=25, rating=4.8,
                   completed_jobs=214, address="Lekki-Epe Expressway, Lagos",
                   description="Mobile mechanic for diagnostics, batteries, tyres and roadside repairs.", phone_suffix="0101"),
    _demo_provider(login="ajah.mechanics", business_name="Ajah Express Mechanics (Demo)", service_type="mechanic",
                   lat=6.4660, lon=3.5650, radius_km=15, price_minor=1200000, eta_minutes=35, rating=4.6,
                   completed_jobs=120, address="Ajah, Lagos",
                   description="Roadside mechanics covering Ajah and Sangotedo.", phone_suffix="0102"),
    _demo_provider(login="ikoyi.diagnostics", business_name="Ikoyi Diagnostics Auto (Demo)", service_type="mechanic",
                   lat=6.4541, lon=3.4340, radius_km=10, price_minor=1850000, eta_minutes=30, rating=4.9,
                   completed_jobs=88, address="Ikoyi, Lagos",
                   description="Diagnostic call-out service for Ikoyi and Victoria Island.", phone_suffix="0103"),
    _demo_provider(login="vi.autoclinic", business_name="Victoria Island Auto Clinic (Demo)", service_type="mechanic",
                   lat=6.4281, lon=3.4219, radius_km=8, price_minor=2000000, eta_minutes=30, rating=4.7,
                   completed_jobs=310, address="Victoria Island, Lagos",
                   description="Auto clinic and mobile mechanic for Victoria Island.", phone_suffix="0104"),
    _demo_provider(login="surulere.pros", business_name="Surulere Breakdown Pros (Demo)", service_type="mechanic",
                   lat=6.5000, lon=3.3580, radius_km=10, price_minor=1100000, eta_minutes=30, rating=4.5,
                   completed_jobs=75, address="Surulere, Lagos",
                   description="Roadside mechanic for Surulere and Yaba.", phone_suffix="0105"),
    _demo_provider(login="mainland.motors", business_name="Mainland Motors (Demo)", service_type="mechanic",
                   lat=6.6018, lon=3.3515, radius_km=12, price_minor=1300000, eta_minutes=30, rating=4.4,
                   completed_jobs=64, address="Ikeja, Lagos", available=False,
                   description="Ikeja-based mechanic (currently offline in the demo data).", phone_suffix="0106"),
    _demo_provider(login="pending.autofix", business_name="Pending Auto Fix (Demo)", service_type="mechanic",
                   lat=6.4400, lon=3.5150, radius_km=15, price_minor=1000000, eta_minutes=20, rating=5.0,
                   completed_jobs=0, address="Lekki, Lagos", verification=VerificationStatus.PENDING_VERIFICATION,
                   description="Awaiting verification - must never receive live offers.", phone_suffix="0107"),
    # --- Roadside: towing ---------------------------------------------------
    _demo_provider(login="lekki.towing", business_name="Lekki Towing & Recovery (Demo)", service_type="towing",
                   lat=6.4380, lon=3.5150, radius_km=15, price_minor=3500000, eta_minutes=30, rating=4.7,
                   completed_jobs=64, address="Lekki-Epe Expressway, Lagos",
                   description="Towing and vehicle recovery along the Lekki-Epe corridor.", phone_suffix="0108"),
    _demo_provider(login="ajah.towing", business_name="Ajah Heavy Tow (Demo)", service_type="towing",
                   lat=6.4660, lon=3.5650, radius_km=12, price_minor=4000000, eta_minutes=40, rating=4.5,
                   completed_jobs=41, address="Ajah, Lagos",
                   description="Towing for cars and light vans in Ajah.", phone_suffix="0109"),
    _demo_provider(login="suspended.towing", business_name="Suspended Towing Co (Demo)", service_type="towing",
                   lat=6.4390, lon=3.5160, radius_km=15, price_minor=3000000, eta_minutes=25, rating=4.0,
                   completed_jobs=10, address="Lekki, Lagos", verification=VerificationStatus.SUSPENDED,
                   description="Suspended demo provider - must never receive offers.", phone_suffix="0110"),
    # --- Home services: electricians ---------------------------------------
    _demo_provider(login="powerfix.electricians", business_name="Lekki PowerFix Electricians (Demo)", service_type="electrician",
                   lat=6.4478, lon=3.4720, radius_km=12, price_minor=1000000, eta_minutes=30, rating=4.8,
                   completed_jobs=150, address="Lekki Phase 1, Lagos",
                   description="Licensed electricians for wiring, sockets and power faults.", phone_suffix="0201"),
    _demo_provider(login="ikoyi.currents", business_name="Ikoyi Currents Electrical (Demo)", service_type="electrician",
                   lat=6.4541, lon=3.4340, radius_km=6, price_minor=1400000, eta_minutes=35, rating=4.7,
                   completed_jobs=60, address="Ikoyi, Lagos",
                   description="Electrical fault-finding and repairs for Ikoyi.", phone_suffix="0202"),
    _demo_provider(login="yaba.volt", business_name="Yaba Volt Electric (Demo)", service_type="electrician",
                   lat=6.5095, lon=3.3711, radius_km=10, price_minor=850000, eta_minutes=25, rating=4.6,
                   completed_jobs=90, address="Yaba, Lagos",
                   description="Electricians serving Yaba, Surulere and Maryland.", phone_suffix="0203"),
    _demo_provider(login="ikeja.electricians", business_name="Ikeja Certified Electricians (Demo)", service_type="electrician",
                   lat=6.6018, lon=3.3515, radius_km=12, price_minor=900000, eta_minutes=30, rating=4.5,
                   completed_jobs=110, address="Ikeja, Lagos",
                   description="Electricians for Ikeja, Ogba and Agege.", phone_suffix="0204"),
    # --- Home services: plumbers -------------------------------------------
    _demo_provider(login="lekki.plumbing", business_name="Lekki Leak Masters Plumbing (Demo)", service_type="plumber",
                   lat=6.4478, lon=3.4720, radius_km=10, price_minor=900000, eta_minutes=30, rating=4.7,
                   completed_jobs=80, address="Lekki Phase 1, Lagos", quote_method="on_assessment",
                   description="Plumbing repairs; call-out fee with final quote on assessment.", phone_suffix="0301"),
    _demo_provider(login="yaba.plumbing", business_name="Yaba Pipeworks Plumbing (Demo)", service_type="plumber",
                   lat=6.5095, lon=3.3711, radius_km=10, price_minor=750000, eta_minutes=25, rating=4.6,
                   completed_jobs=70, address="Yaba, Lagos",
                   description="Plumbing repairs for Yaba and Surulere.", phone_suffix="0302"),
    _demo_provider(login="surulere.plumbing", business_name="Surulere Drain Doctors (Demo)", service_type="plumber",
                   lat=6.5000, lon=3.3580, radius_km=8, price_minor=800000, eta_minutes=35, rating=4.4,
                   completed_jobs=45, address="Surulere, Lagos", quote_method="on_assessment",
                   description="Blocked drains and leak repairs in Surulere.", phone_suffix="0303"),
    # --- Home services: technicians ----------------------------------------
    _demo_provider(login="lekki.tech", business_name="Lekki Home Tech Pro (Demo)", service_type="technician",
                   lat=6.4478, lon=3.4720, radius_km=12, price_minor=1000000, eta_minutes=35, rating=4.7,
                   completed_jobs=55, address="Lekki Phase 1, Lagos",
                   description="AC, fridge and appliance repair technicians.", phone_suffix="0401"),
    _demo_provider(login="yaba.appliances", business_name="Yaba Appliance Care (Demo)", service_type="technician",
                   lat=6.5095, lon=3.3711, radius_km=10, price_minor=800000, eta_minutes=30, rating=4.5,
                   completed_jobs=48, address="Yaba, Lagos",
                   description="Home appliance diagnosis and repair in Yaba.", phone_suffix="0402"),
]


def seed_demo(db: Session, settings: Settings) -> dict:
    """Create demo providers and login accounts if they do not exist yet."""
    created = {"providers": 0, "users": 0}
    password_hash = hash_password(settings.demo_password)

    def ensure_user(email: str, role: str, display_name: str, provider_id: str | None = None) -> None:
        existing = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if existing is not None:
            return
        db.add(
            User(
                email=email,
                password_hash=password_hash,
                role=role,
                display_name=display_name,
                provider_id=provider_id,
            )
        )
        created["users"] += 1

    ensure_user("admin@onecall.demo", Role.ADMIN, "ONECALL Admin")
    ensure_user("ops@onecall.demo", Role.OPERATIONS, "ONECALL Operations")

    for index, spec in enumerate(DEMO_PROVIDERS):
        provider = db.execute(
            select(Provider).where(Provider.business_name == spec["business_name"])
        ).scalar_one_or_none()
        if provider is None:
            provider = Provider(
                business_name=spec["business_name"],
                description=spec["description"],
                category=spec["category"],
                contact_phone=spec["phone"],
                contact_email=f"{spec['login']}@onecall.demo",
                address=spec["address"],
                lat=spec["lat"],
                lon=spec["lon"],
                service_radius_km=spec["radius_km"],
                verification_status=spec["verification"],
                verification_label=spec["label"],
                account_status=spec["account_status"],
                availability=spec["available"],
                rating=spec["rating"],
                completed_jobs=spec["completed_jobs"],
                is_demo=True,
            )
            db.add(provider)
            db.flush()
            db.add(
                ProviderService(
                    provider_id=provider.id,
                    service_type=spec["service_type"],
                    description=spec["description"],
                    base_price_minor=spec["price_minor"],
                    currency="NGN",
                    quote_method=spec["quote_method"],
                    default_eta_minutes=spec["eta_minutes"],
                )
            )
            created["providers"] += 1
        ensure_user(
            f"{spec['login']}@onecall.demo",
            Role.PROVIDER,
            spec["business_name"],
            provider_id=provider.id,
        )
    db.flush()
    return created


def main() -> None:  # pragma: no cover - CLI entry point
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        result = seed_demo(db, settings)
        db.commit()
    print(
        "Seed complete:",
        result,
        f"(total demo providers configured: {len(DEMO_PROVIDERS)})",
    )


if __name__ == "__main__":  # pragma: no cover
    main()
