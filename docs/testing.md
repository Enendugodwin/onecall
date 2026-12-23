# ONECALL — Testing

## How to run

```bash
# Backend - 184 tests, no network, no credentials required
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q

# Frontend — type-check + production build
cd ../frontend
npm install
npm run typecheck
npm run build
```

Each test gets its own temporary SQLite database and a fresh FastAPI app (demo data seeded). The
hosted LLM is exercised with a deterministic fake client, and Twilio is exercised with signed HTTP
requests and a WebSocket client that speaks the Conversation Relay protocol.

## Latest local result (2026-12-23)

| Suite | Result |
| --- | --- |
| `pytest -q` (backend) | **184 passed**, 0 failed — 126 s — Python 3.12.10, SQLAlchemy 2.1.10, FastAPI 0.168.4, Windows 11 |
| `npm run build` (frontend) | **Compiled successfully**; TypeScript check passed; 7 routes generated incl. `/demo` (Next.js 16.5.3, Twilio-Console-style light theme) |
| Live browser check | Landing, `/demo`, `/provider`, `/ops`, `/track/[id]` driven in Chromium against a running backend; full call → offer → accept → tracking flow, guided Demo Mode scenarios (incl. "Text a long address mid-call"), and the interactive **Text ONECALL** composer verified |
| Live WebSocket check | Real `uvicorn` process driven by a Conversation Relay client: roadside, electrician + accept, emergency, towing decline → fallback → complete; sweeper timeout fallback observed |

## Test inventory

| File | Tests | Covers |
| --- | --- | --- |
| `tests/test_rules.py` | 31 | Emergency phrases for every kind, non-emergency negatives, guidance safety (112, no dispatch claims), service classification (incl. towing precedence and multi-intent), yes/no detection, safety affirmation, longest-alias geocoding |
| `tests/test_providers.py` | 11 | Ranked discovery for Lekki-Epe / Yaba / Lekki Phase 1, verified/active/available/radius filtering (pending, suspended, offline, out-of-radius excluded), fallback chain order, ranking score, stored quotes, haversine |
| `tests/test_dispatch.py` | 13 | State-machine transition table; approval-required and approval-mismatch rejection; booking + immutable events; idempotent offers; decline → fallback chain → EXPIRED/escalation; acceptance + notification; wrong-provider protection; expired offers rejected; timeout sweeper → fallback; provider status transitions incl. invalid jumps; completion increments jobs; cancellation cancels offers; duplicate request idempotency; public projection hides private fields |
| `tests/test_emergency.py` | 5 | Emergency detection through the orchestrator creates a simulated incident with guidance and escalation event, captures follow-up location, works with all providers offline, operator acknowledge/close, all five emergency kinds |
| `tests/test_orchestrator_scripted.py` | 10 | Full roadside dialogue with honest pre/post acceptance replies; electrician flow; location correction; declining quote creates no booking; provider decline + fallback + second provider acceptance; multi-intent electrician + clinic; no provider available → human escalation; cancel flow; greetings/unknown/human handoff; emergency interrupts a service flow |
| `tests/test_llm_agent.py` | 12 | Tool registry completeness + schema shape; validation errors; provider-only tools refuse caller context; tool-calling loop executes tools and returns content; LLM failure/timeout fallback to scripted; tool-iteration exhaustion fallback; truth guard blocks false acceptance and false emergency dispatch; guard allows claim after real acceptance; guard appends simulation notice; empty reply; **misbehaving LLM cannot bypass caller approval** |
| `tests/test_voice_relay.py` | 8 | Relay lifecycle + hang-up closes call; partial prompts combine into one turn; interrupt recorded and conversation continues; DTMF 1 = yes; malformed/error/info messages ignored; reconnect reuses conversation and state; events WebSocket auth + delivery; provider event filtering |
| `tests/test_security.py` | 9 | scrypt hashing; JWT round-trip/expiry/tamper; Twilio webhook signature (missing, invalid, tampered params, valid, connect-action); WebSocket signature validation; validation skipped without auth token; RBAC between provider/ops/anonymous/invalid token; failed login audited; provider cannot accept/decline another provider's offer (IDOR); health + catalog |
| `tests/test_notifications.py` | 7 | Money and message formatting, tracking links, simulated delivery recording, failed/exploding sender recorded without breaking acceptance, sender selection by configuration, API-key credentials enabling REST features without an Auth Token |
| `tests/test_emergency_connect.py` | 9 | Config resolution + destination validation (live mode refused without credentials → simulated); default stays simulated with no handoff; **live transfer** WS dialog → `end` handoff → `<Dial><Number>…` TwiML → dial-action completed/no-answer outcomes; **live bridge** → `calls.create` on the caller's behalf → conference TwiML → token-protected responder TwiML → outbound status callbacks (connected/completed/no-answer redirect); caller hang-up cancels outbound leg; immediate outbound failure; live-mode guard blocks dispatch claims; signed `/twiml/connect-action` with `HandoffData`; token scope separation |
| `tests/test_call_routing.py` | 12 | Directory alias lookup + phone validation; simulated routing reads the number with no route; unknown contact; weak vs strong routing phrases; inactive contact; **live transfer** routing WS → handoff → `<Dial>` → completed/failed; **live bridge** routing → outbound call + conference + responder TwiML + status callbacks + hang-up cancel; routing config resolution; ops directory/knowledge/routes API + RBAC + audit; health reports modes |
| `tests/test_knowledge_sms.py` | 12 | Recipe lookup/keyword scoring/candidates; demo-labelled SMS body limit; `send_information_sms` simulated notification recorded; cook-a-meal → ask → choose flow; unknown choice keeps asking; direct recipe request; SMS sent via injected sender; failed SMS reported honestly; **LLM-generated SMS content** stored with `source="llm_agent"` and AI-generated label, stored entries take priority over LLM drafts, generated entries reused by scripted mode, validation/min-length/slug-uniqueness/invalid-content tool error |
| `tests/test_demo_mode.py` | 18 | `/api/demo/*` 404 when `DEMO_MODE=false`; scenario catalogue (12 scenarios); all guided scenarios (roadside accept, electrician, emergency simulated + location, multi-intent, decline→fallback, location correction, bank routing honest in simulated mode, recipe SMS uses demo sender not the real sender, passport checklist, driver's licence official link, provider directions maps link, SMS address mid-call); interactive session with provider decline/accept/truthful tracking/end-call lock + **caller text endpoint** (`/text` links simulated SMS to the call); validation errors; **live handoff suppression and zero dialling with live emergency/routing config** |
| `tests/test_personal_assistant.py` | 17 | Government guides seeded + public API (7 guides, disclaimers, no amount guessing); scripted driver's licence → checklist SMS; passport renewal → official link only; government tools with a real sender report `sent` and bodies ≤600 chars; unknown government service sends nothing; directions SMS requires an accepted provider, then maps directions link + pin; tracking link SMS; **inbound SMS webhook** (signature path, XML confirmation, linked to active call + `caller_sms` event, `get_caller_messages`, idempotent MessageSid, no link without a call, never links to demo calls, non-location text acknowledged); LLM history exposes the SMS as caller context; ops government/SMS endpoints + RBAC; saved-location memory across calls; cross-call booking update memory |
| `tests/test_api.py` | 9 | Provider availability toggling changes discovery; portal offer accept + job lifecycle + invalid transitions + cross-provider denial; decline via API triggers fallback; ops overview/bookings/events/calls/providers/cancel/audit; incident acknowledge/close; provider verification updates; caller tracking/cancel/409/404; security headers; login rate limiting |
| `tests/test_e2e_roadside.py` | 1 | **Complete roadside booking** through the Conversation Relay WebSocket → provider portal REST → caller tracking → provider job lifecycle → completion → notifications → ops dashboard records → completed-call cleanup |

The end-to-end test is the scripted equivalent of Demo A and doubles as the regression suite for the
full lifecycle.

## Mapping to the hackathon testing strategy

| Plan group | Required cases | Covered by |
| --- | --- | --- |
| Voice | connection, continuity, interruptions, silence, hang-up | `test_voice_relay.py` (silence: no prompt is produced for silence; empty prompt handled in orchestrator guard); real PSTN audio to be checked live |
| Intent | mechanic, plumber, medical emergency, ambiguous request | `test_rules.py`, `test_emergency.py`, `test_orchestrator_scripted.py` |
| Location | correct, incomplete, correction, unavailable | `test_rules.py`, `test_orchestrator_scripted.py::test_caller_can_correct_location_before_approval`, `test_orchestrator_scripted.py::test_no_provider_available_escalates_without_booking` |
| Provider discovery | available, unavailable, unverified, outside area | `test_providers.py` |
| Booking | approval, rejection, duplicate, cancellation | `test_dispatch.py`, `test_orchestrator_scripted.py`, `test_api.py` |
| Dispatch | acceptance, timeout, fallback, status update | `test_dispatch.py`, `test_voice_relay.py`, `test_e2e_roadside.py` |
| Emergency | high-risk classification, escalation, no false dispatch | `test_emergency.py`, `test_llm_agent.py` guard tests |
| Security | invalid Twilio signature, unauthorised provider/admin | `test_security.py`, `test_api.py` |
| Reliability | LLM timeout, notification failure, tool failure, reconnect | `test_llm_agent.py`, `test_notifications.py`, `test_voice_relay.py::test_reconnect_reuses_existing_conversation`; database failure returns safe errors via exception handling |
| Concurrency | simultaneous calls and offers | Not stress-tested with a load generator; covered structurally by per-call conversations, unique offer/booking constraints and idempotency. Run a k6/Locust pass on the deployed stack before the final demo. |
| Live connections | emergency/routing transfer + bridge | `test_emergency_connect.py`, `test_call_routing.py` (protocol & state with a fake Twilio telephony client) |
| SMS information | recipe lookup, LLM-generated content, delivery honesty | `test_knowledge_sms.py` |
| Demo Mode | scenarios, interactive session, provider actions, safety | `test_demo_mode.py` |
| Personal assistant | government guides, SMS links/directions, inbound SMS during a call, memory | `test_personal_assistant.py` |

## Not verified by the automated suite (requires credentials / infrastructure)

1. **Live Twilio PSTN call** — Conversation Relay onboarding, real STT/TTS audio quality and latency.
   The WebSocket protocol and Twilio signatures are tested with local clients and the official
   `RequestValidator`. The Twilio API key was verified to authenticate, but account-scoped checks
   need `TWILIO_ACCOUNT_SID` (Twilio error 70004 without it).
2. **PostgreSQL + PostGIS path** — the SQL in `search_providers` uses `ST_DistanceSphere` on
   PostgreSQL; migrations and the app were exercised on SQLite only in this environment (no Docker
   engine / PostgreSQL server available here). Run `test_providers.py` against PostgreSQL before the
   final demo (`DATABASE_URL=postgresql+psycopg://… pytest tests/test_providers.py` — tests create
   tables per app via `AUTO_CREATE_TABLES=true` and seed demo data).
3. **Hosted LLM** — the OpenAI-compatible adapter is tested with a fake client; a real key is needed
   to validate model latency, tool-call reliability and voice phrasing.
4. **Docker images / Compose** — files are provided; build and run on the target VPS.
5. **Voice latency targets** (~2 s response start) — measure on live calls; the scripted path is fast,
   hosted-LLM latency depends on the provider (8 s timeout with fallback to scripted).
