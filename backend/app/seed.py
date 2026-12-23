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
from .models import Base, DirectoryContact, GovernmentService, KnowledgeSource, Provider, ProviderService, User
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


# ---------------------------------------------------------------------------
# Demo contact directory (for call routing)
# ---------------------------------------------------------------------------
# +1 555 0100-0199 is a reserved fictional range: these placeholders are not
# real numbers. Update an entry's phone numbers before enabling live routing.
DEMO_CONTACTS: list[dict] = [
    {
        "display_name": "GTBank Customer Support (Demo)",
        "organization": "Guaranty Trust Bank",
        "department": "Customer Support",
        "category": "business_support",
        "description": (
            "Demo directory entry. The stored number is a fictional placeholder "
            "(+1 555 0100-0199 is reserved for fiction). Replace it with GTBank's official "
            "customer care line before enabling live call routing."
        ),
        "aliases": [
            "gtbank",
            "gt bank",
            "gtb",
            "gtworld",
            "guaranty trust",
            "guaranty trust bank",
            "gtbank customer support",
            "gtbank customer care",
        ],
        "phone_numbers": ["+15550100117"],
        "country": "NG",
        "is_demo": True,
        "active": True,
    },
    {
        "display_name": "Demo Telecom Customer Care (Demo)",
        "organization": "Demo Telecom",
        "department": "Customer Care",
        "category": "business_support",
        "description": "Demo telecom customer care entry using a fictional placeholder number.",
        "aliases": ["demo telecom", "telecom customer care", "my network provider", "network customer care"],
        "phone_numbers": ["+15550100118"],
        "country": "NG",
        "is_demo": True,
        "active": True,
    },
    {
        "display_name": "Demo Health Clinic, Yaba (Demo)",
        "organization": "Demo Health Clinic",
        "department": "Appointments",
        "category": "health",
        "description": "Demo clinic entry for directory routing and information examples.",
        "aliases": ["demo health clinic", "clinic in yaba", "health clinic", "clinic appointment"],
        "phone_numbers": ["+15550100119"],
        "country": "NG",
        "is_demo": True,
        "active": True,
    },
]

# ---------------------------------------------------------------------------
# Demo SMS knowledge library (recipes — demonstration content only)
# ---------------------------------------------------------------------------
DEMO_KNOWLEDGE: list[dict] = [
    {
        "slug": "jollof-rice",
        "title": "Jollof Rice",
        "category": "recipe",
        "keywords": ["jollof", "jollof rice", "party jollof", "jollof recipe"],
        "summary": "long-grain rice, ripe tomatoes, red bell pepper, scotch bonnet, onions, tomato paste, vegetable oil, chicken stock, curry powder, thyme, bay leaves, salt, ginger and garlic",
        "sms_body": (
            "Jollof Rice (serves 4). Ingredients: 2 cups long-grain rice; 4 tomatoes; 1 red bell pepper; "
            "1 scotch bonnet; 2 onions; 2 tbsp tomato paste; 1/3 cup vegetable oil; 2 cups chicken stock; "
            "1 tsp each curry powder, thyme and salt; 1 bay leaf; ginger and garlic. Steps: 1) Blend tomatoes, "
            "pepper, scotch bonnet and one onion. 2) Fry tomato paste in oil for 3 minutes, add the blend and "
            "fry 10-15 minutes until thick. 3) Stir in stock, spices and rinsed rice. 4) Cover and steam on low "
            "heat for 25-30 minutes. 5) Fluff and serve."
        ),
        "is_demo": True,
        "active": True,
    },
    {
        "slug": "fried-rice",
        "title": "Nigerian Fried Rice",
        "category": "recipe",
        "keywords": ["fried rice", "fried rice recipe"],
        "summary": "long-grain rice, mixed vegetables, liver or chicken, onions, curry powder, thyme, vegetable oil, stock and seasoning",
        "sms_body": (
            "Nigerian Fried Rice (serves 4). Ingredients: 2 cups long-grain rice; 1 cup mixed vegetables; "
            "150g liver or chicken; 1 onion; 1 tsp curry powder; 1/2 tsp thyme; 3 tbsp vegetable oil; "
            "1 cup stock; salt and seasoning. Steps: 1) Cook rice until just tender, drain and spread to cool. "
            "2) Stir-fry diced onion, meat and vegetables in oil for 4-5 minutes. 3) Add rice, curry, thyme, "
            "stock and seasoning; stir-fry 3-5 minutes and serve hot."
        ),
        "is_demo": True,
        "active": True,
    },
    {
        "slug": "egusi-soup",
        "title": "Egusi Soup",
        "category": "recipe",
        "keywords": ["egusi", "egusi soup", "melon soup", "egusi recipe"],
        "summary": "ground melon seeds (egusi), palm oil, beef or stockfish, leafy greens, onions, pepper, ground crayfish, seasoning cubes and salt",
        "sms_body": (
            "Egusi Soup (serves 4). Ingredients: 1.5 cups ground melon seeds (egusi); 1/3 cup palm oil; "
            "300g beef or stockfish; 2 cups washed leafy greens; 1 onion; 1 scotch bonnet; 2 tbsp ground "
            "crayfish; 2 seasoning cubes; salt. Steps: 1) Blend egusi with onion and a little water into a "
            "paste. 2) Heat palm oil, add the paste and fry 8-10 minutes in small lumps. 3) Add stock, meat, "
            "pepper, crayfish and seasoning; simmer 10 minutes. 4) Stir in leafy greens and cook 3 minutes. "
            "Serve with a swallow or rice."
        ),
        "is_demo": True,
        "active": True,
    },
    {
        "slug": "pancakes",
        "title": "Pancakes",
        "category": "recipe",
        "keywords": ["pancake", "pancakes", "pancake recipe"],
        "summary": "flour, eggs, milk, sugar, baking powder, a pinch of salt, butter and vanilla",
        "sms_body": (
            "Pancakes (about 8). Ingredients: 1 cup flour; 2 eggs; 3/4 cup milk; 2 tbsp sugar; "
            "2 tsp baking powder; 1/2 tsp salt; 2 tbsp melted butter; 1 tsp vanilla. Steps: 1) Whisk flour, "
            "sugar, baking powder and salt. 2) Beat in eggs, milk, butter and vanilla until smooth. "
            "3) Scoop onto a lightly oiled hot pan and cook each side 1-2 minutes until golden."
        ),
        "is_demo": True,
        "active": True,
    },
    {
        "slug": "beans-porridge",
        "title": "Beans Porridge",
        "category": "recipe",
        "keywords": ["beans", "bean porridge", "beans porridge", "ewa", "ewa riro", "beans recipe"],
        "summary": "brown or black-eyed beans, onions, palm oil, tomatoes, pepper, crayfish, stock, salt and seasoning",
        "sms_body": (
            "Beans Porridge (serves 4). Ingredients: 2 cups brown or black-eyed beans; 1 onion; "
            "3 tbsp palm oil; 2 tomatoes; 1 scotch bonnet; 2 tbsp ground crayfish; 2 cups stock; "
            "1 seasoning cube; salt. Steps: 1) Soak beans 4 hours, rinse, then boil until soft (about 40-50 "
            "minutes). 2) Blend tomatoes, pepper and onion; cook in palm oil for 8 minutes. 3) Add the beans, "
            "stock, crayfish, seasoning and salt. 4) Simmer on low heat 10-15 minutes until thick."
        ),
        "is_demo": True,
        "active": True,
    },
    {
        "slug": "tomato-stew",
        "title": "Tomato Stew",
        "category": "recipe",
        "keywords": ["tomato stew", "obe ata", "stew recipe", "tomato stew recipe"],
        "summary": "tomatoes, red bell pepper, scotch bonnet, onions, tomato paste, vegetable oil, chicken stock, thyme, curry powder and salt",
        "sms_body": (
            "Tomato Stew (serves 4). Ingredients: 6 tomatoes; 2 red bell peppers; 1 scotch bonnet; "
            "2 onions; 2 tbsp tomato paste; 1/2 cup vegetable oil; 1 cup chicken stock; 1/2 tsp each thyme, "
            "curry powder and salt. Steps: 1) Blend tomatoes, peppers and one onion. 2) Fry tomato paste in "
            "oil for 3 minutes, add the blend and fry 15-20 minutes until the oil separates. 3) Add stock, "
            "spices and sliced onion; simmer 10 minutes. Serve with rice, yam or potatoes."
        ),
        "is_demo": True,
        "active": True,
    },
]


# ---------------------------------------------------------------------------
# Government service guides (curated public-information summaries)
# ---------------------------------------------------------------------------
# These are plain-language guides assembled from public information, not an
# official government feed. Requirements and fees change; every reply and SMS
# tells the caller to confirm on the official portal. No fees are hard-coded.
_GUIDE_NOTE = (
    "Curated public-service guide reviewed December 2026 — not an official government feed. "
    "Requirements, fees and steps can change; always confirm on the official portal before paying or travelling."
)

DEMO_GOVERNMENT_SERVICES: list[dict] = [
    {
        "slug": "drivers-licence-new",
        "name": "New driver's licence",
        "agency": "Federal Road Safety Corps (FRSC)",
        "category": "licensing",
        "aliases": [
            "driver's licence", "drivers licence", "driver's license", "drivers license",
            "driving licence", "driving license", "get a driver licence", "get a drivers license",
            "new licence", "new license", "learners permit", "learner's permit", "frsc",
        ],
        "summary": (
            "New driver's licences in Nigeria are issued by the Federal Road Safety Corps (FRSC). "
            "Apply on the official FRSC driver's licence portal, pay the fee shown there, then attend "
            "a licence centre for biometric capture and your driving test where required."
        ),
        "documents": [
            "A valid means of identification (NIN slip, national ID card or international passport)",
            "Proof of age (birth certificate or sworn age declaration)",
            "Passport photographs as requested by the portal",
            "Learner's permit and driving-school or test records where applicable",
        ],
        "steps": [
            "Apply on the official FRSC driver's licence portal (nigeriadriverslicence.frsc.gov.ng) and complete the application form.",
            "Pay the fee shown on the portal for your chosen validity period and vehicle category.",
            "Book and attend an FRSC Driver's Licence Centre for biometric capture, eye/medical check and driving test where required.",
            "Collect your temporary licence or acknowledgement and track your permanent card.",
        ],
        "fee_note": "Fees depend on licence validity and vehicle category and can change — confirm the exact amount on the official portal before paying.",
        "processing_note": "A temporary licence is often issued after capture; permanent cards take longer — confirm the timeline at your centre.",
        "official_url": "https://nigeriadriverslicence.frsc.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "drivers-licence-renewal",
        "name": "Driver's licence renewal",
        "agency": "Federal Road Safety Corps (FRSC)",
        "category": "licensing",
        "aliases": [
            "renew my driver's licence", "renew my drivers licence", "renew my driver's license",
            "renew my drivers license", "renew driver's licence", "renew drivers license",
            "driver's licence renewal", "drivers licence renewal", "driver's license renewal",
            "drivers license renewal", "licence renewal", "license renewal", "renew my licence",
            "renew my license", "frsc",
        ],
        "summary": (
            "You can renew a Nigerian driver's licence through the FRSC portal, normally starting from "
            "about 30 days before it expires. Apply and pay online, then attend a Driver's Licence "
            "Centre for a biometric refresh before collecting your new card."
        ),
        "documents": [
            "Your current or expired driver's licence number",
            "NIN or another valid means of identification",
            "Passport photographs as requested by the portal",
        ],
        "steps": [
            "Start a renewal application on the official FRSC driver's licence portal (nigeriadriverslicence.frsc.gov.ng).",
            "Confirm your details, choose the validity period and pay the fee shown on the portal.",
            "Book and attend a Driver's Licence Centre for biometric capture or refresh.",
            "Collect your temporary licence and track your permanent card.",
        ],
        "fee_note": "Renewal fees depend on the validity period (for example 3 or 5 years) and vehicle category — confirm the exact amount on the official portal.",
        "processing_note": "Renewals are usually faster than first-time applications once your biometrics are refreshed — confirm at your centre.",
        "official_url": "https://nigeriadriverslicence.frsc.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "passport-new",
        "name": "New international passport",
        "agency": "Nigeria Immigration Service (NIS)",
        "category": "identity",
        "aliases": [
            "international passport", "new passport", "apply for a passport", "get a passport",
            "passport application", "first passport", "nigerian passport", "passport",
            "immigration",
        ],
        "summary": (
            "Nigerian passports are issued by the Nigeria Immigration Service (NIS). Apply and pay on "
            "the official passport portal (passport.immigration.gov.ng), book an appointment, then "
            "attend the passport office for biometrics and document checks."
        ),
        "documents": [
            "National Identification Number (NIN)",
            "Birth certificate or age declaration",
            "Documents showing Nigerian citizenship or parentage as requested by the portal",
            "Recent passport photographs (uploaded where required)",
            "A valid means of identification",
        ],
        "steps": [
            "Fill the application on the official NIS passport portal (passport.immigration.gov.ng) and upload the required details.",
            "Pay the passport fee shown on the portal and choose your passport type and validity.",
            "Book an appointment at your chosen passport office.",
            "Attend with your documents for biometric capture and interview, then track production and collect.",
        ],
        "fee_note": "Fees depend on passport type, age and validity and can change — confirm the exact amount on the official portal.",
        "processing_note": "Processing times vary by office and passport type — the portal shows current timelines.",
        "official_url": "https://passport.immigration.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "passport-renewal",
        "name": "Passport renewal or re-issue",
        "agency": "Nigeria Immigration Service (NIS)",
        "category": "identity",
        "aliases": [
            "renew my passport", "renew passport", "passport renewal", "renewal of passport",
            "renewal of my passport", "renew my international passport", "renew international passport",
            "expired passport", "reissue my passport", "re-issue passport", "lost passport",
            "passport reissue", "passport",
        ],
        "summary": (
            "You can renew or re-issue a Nigerian passport on the official NIS passport portal. "
            "Apply and pay online, book an appointment, and attend the passport office for biometrics; "
            "Nigerians abroad use the NIS diaspora portal (passportintl.immigration.gov.ng)."
        ),
        "documents": [
            "Old passport (or a police report if it was lost)",
            "National Identification Number (NIN)",
            "Birth certificate or age declaration where required",
            "Passport photograph upload as requested by the portal",
            "Completed application and payment confirmation",
        ],
        "steps": [
            "Start a renewal or re-issue application on the official NIS passport portal (passport.immigration.gov.ng).",
            "Complete your details, pay the fee shown and book an appointment at your chosen passport office.",
            "Attend with your documents for biometric capture and document checks.",
            "Track the application on the portal and collect your new passport when ready.",
        ],
        "fee_note": "Fees depend on passport type/validity and any re-issue category — confirm the exact amount on the official portal.",
        "processing_note": "Timelines vary by office and application type — check the current estimate on the portal.",
        "official_url": "https://passport.immigration.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "nin-enrolment",
        "name": "National Identification Number (NIN)",
        "agency": "National Identity Management Commission (NIMC)",
        "category": "identity",
        "aliases": [
            "nin", "national identification number", "national id", "national identity number",
            "nimc", "id card", "national identity card", "enrol for nin", "get my nin", "nin slip",
        ],
        "summary": (
            "NIN enrolment is handled by NIMC. Book or visit an enrolment centre with your documents, "
            "capture your biometrics and collect your NIN slip; the NIN is normally required for a "
            "passport and a driver's licence."
        ),
        "documents": [
            "Birth certificate or age declaration",
            "A valid means of identification",
            "Proof of address where requested",
            "Passport photographs as requested at the centre",
        ],
        "steps": [
            "Locate and book an enrolment centre through NIMC (nimc.gov.ng).",
            "Attend with your documents for data capture and biometrics (fingerprints, photo, signature).",
            "Collect your NIN slip or acknowledgement and follow up on your ID card.",
        ],
        "fee_note": "Some NIMC services have fees and others are free — confirm on the official NIMC website before paying anyone.",
        "processing_note": "Card collection timelines vary by centre — confirm current procedures on the NIMC website.",
        "official_url": "https://nimc.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "tin-registration",
        "name": "Tax Identification Number (TIN)",
        "agency": "Federal Inland Revenue Service (FIRS) and state revenue services",
        "category": "tax",
        "aliases": [
            "tax identification number", "tin number", "my tin", "get a tin", "register for tax",
            "tax registration", "tax id", "firs", "tax identification",
        ],
        "summary": (
            "Individuals and businesses can register for a Tax Identification Number (TIN) through "
            "FIRS or their state internal revenue service. Have your ID and address details ready — "
            "companies normally also need their CAC registration. Confirm the current channel on the "
            "FIRS website (firs.gov.ng)."
        ),
        "documents": [
            "A valid means of identification",
            "Proof of address",
            "CAC certificate and incorporation documents for companies",
            "Phone number and email address",
        ],
        "steps": [
            "Visit the FIRS website (firs.gov.ng) or your state internal revenue service to start registration.",
            "Complete the taxpayer registration form with your ID and address details.",
            "Companies should have their CAC registration details ready.",
            "Keep the TIN confirmation for filing and payments.",
        ],
        "fee_note": "TIN registration is generally free — confirm on the official FIRS or state revenue website before paying any agent.",
        "processing_note": "Online registration is often quick; confirm current timelines on the official website.",
        "official_url": "https://www.firs.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
    {
        "slug": "business-name-cac",
        "name": "Business name or company registration",
        "agency": "Corporate Affairs Commission (CAC)",
        "category": "business",
        "aliases": [
            "business registration", "register a business", "register my business", "register a company",
            "company registration", "business name registration", "register business name",
            "incorporate a company", "cac", "register a business name",
        ],
        "summary": (
            "Business names and companies are registered with the Corporate Affairs Commission (CAC). "
            "Create an account on the CAC portal, search and reserve a name, complete the registration "
            "and pay the fee shown, then download your certificate."
        ),
        "documents": [
            "Valid means of identification of the proprietor or directors",
            "Passport photograph",
            "Proof of address of the business",
            "Email address and phone number",
            "Memorandum and articles of association for limited companies",
        ],
        "steps": [
            "Create or sign in to your account on the CAC portal (cac.gov.ng).",
            "Search for availability and reserve your business or company name.",
            "Complete the registration form, upload the required documents and pay the fee shown.",
            "Download your certificate and keep the registration details safe.",
        ],
        "fee_note": "Fees depend on the business type and can change — confirm the exact amount on the CAC portal.",
        "processing_note": "Processing time depends on the application type and document checks — track it on the portal.",
        "official_url": "https://www.cac.gov.ng",
        "official_phone": None,
        "source_note": _GUIDE_NOTE,
    },
]


def seed_demo(db: Session, settings: Settings) -> dict:
    """Create demo providers, directory contacts, guides, knowledge entries and logins if missing."""
    created = {"providers": 0, "users": 0, "contacts": 0, "knowledge": 0, "government_services": 0}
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

    for contact_spec in DEMO_CONTACTS:
        existing_contact = db.execute(
            select(DirectoryContact).where(DirectoryContact.display_name == contact_spec["display_name"])
        ).scalar_one_or_none()
        if existing_contact is None:
            db.add(DirectoryContact(**contact_spec))
            created["contacts"] += 1

    for knowledge_spec in DEMO_KNOWLEDGE:
        existing_entry = db.execute(
            select(KnowledgeSource).where(KnowledgeSource.slug == knowledge_spec["slug"])
        ).scalar_one_or_none()
        if existing_entry is None:
            db.add(KnowledgeSource(**knowledge_spec))
            created["knowledge"] += 1

    for service_spec in DEMO_GOVERNMENT_SERVICES:
        existing_service = db.execute(
            select(GovernmentService).where(GovernmentService.slug == service_spec["slug"])
        ).scalar_one_or_none()
        if existing_service is None:
            db.add(GovernmentService(**service_spec))
            created["government_services"] += 1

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
        f"(total demo providers configured: {len(DEMO_PROVIDERS)}, "
        f"directory contacts: {len(DEMO_CONTACTS)}, knowledge entries: {len(DEMO_KNOWLEDGE)}, "
        f"government guides: {len(DEMO_GOVERNMENT_SERVICES)})",
    )


if __name__ == "__main__":  # pragma: no cover
    main()
