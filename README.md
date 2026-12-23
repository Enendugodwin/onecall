# ONECALL

### One Number. One Call. Help Comes to You.

**A real-time, voice-powered AI service dispatcher — built for the Twilio Voice AI Hackathon
(Track 1: Voice AI Agent), Nigeria-first.**

**Public repository:** [github.com/Enendugodwin/onecall](https://github.com/Enendugodwin/onecall) · MIT

ONECALL is not another phone chatbot. A caller dials one number, says what they need in plain
language, confirms their location, hears a provider's price and estimated arrival, approves it out
loud — and ONECALL sends the job to a local provider's portal and **follows through** until the
provider accepts, tracking the job to completion.

> **Demo data notice:** every provider, price, rating and arrival estimate in this repository is
> fictional demonstration data (`(Demo)` names, `DEMO VERIFIED` labels). Emergency escalation is
> **simulated** and is labelled as such in the voice reply and the dashboard. ONECALL never claims
> an ambulance, police or fire service was contacted.

```mermaid
flowchart LR
    Caller["Caller"] -->|phone call| Twilio["Twilio Voice<br/>Conversation Relay"]
    Twilio <-->|"WSS /ws/relay"| Backend["ONECALL backend<br/>FastAPI modular monolith"]
    Twilio -->|"POST /twiml"| Backend
    Backend --- DB[("PostgreSQL + PostGIS<br/>(SQLite in dev/tests)")]
    Backend <-->|REST + WS| Frontend["Next.js interfaces<br/>/ · /track/[id] · /provider · /ops"]
    Provider["Provider"] --> Frontend
    Ops["Operations"] --> Frontend
    Backend -.->|"SMS confirmation + tracking link"| Caller
```

## What is implemented

| Workflow | Status | Caller experience |
| --- | --- | --- |
| **A. Roadside assistance** (mechanic, towing) | Complete lifecycle | *"My car just broke down around Lekki-Epe Expressway…"* → safety check → location → demo providers + quote + ETA → explicit approval → offer to provider → provider accepts/declines in the portal → timeout/fallback → SMS + tracking link → job status to completion |
| **B. Home services** (electrician, plumber, technician) | Complete lifecycle | *"I need an electrician today at Yaba."* → quote → approval → provider accepts → tracking |
| **C. Emergency assistance** | Safety-first, **simulated escalation** | Deterministic detection before any LLM call → approved 112 guidance → high-priority incident in the ops dashboard with acknowledge/close; always labelled simulated; never claims dispatch |
| One number, multiple needs | Scripted adapter + LLM | *"I need an electrician today, and I also want to know where I can get a nearby clinic appointment."* → handled in one call |
| Provider failure / fallback | Complete | Provider declines or 45 s timeout → next ranked provider → caller told honestly → only confirmed after acceptance |

### Live call connections and SMS information

| Capability | Try saying | Behaviour |
| --- | --- | --- |
| **Emergency live connection** (opt-in) | *"My father is having difficulty breathing."* | Default demo = **simulated**. When `EMERGENCY_CONNECT_MODE=transfer` or `bridge` is configured with authorised destination numbers + Twilio REST credentials, the call is handed off via Conversation Relay `end` → `/twiml/connect-action`: **transfer** reroutes the caller's live call (`<Dial><Number>…`); **bridge** has ONECALL call the destination on the caller's behalf and join both in a conference bridge. Without a known location it asks one question first; failures play a fallback telling the caller to dial 112. |
| **Directory call routing** (opt-in) | *"I need to talk to GTBank customer support."* | Looks the caller's words up in the contact directory (seeded `GTBank Customer Support (Demo)`, etc.) and records a `call_routes` row. With `CALL_ROUTING_MODE=transfer\|bridge` + Twilio REST credentials it transfers/bridges to the directory entry; in default **simulated** mode it says routing isn't enabled and reads out the stored number. Same handoff plumbing as emergency. |
| **SMS information** | *"I want to cook a meal."* → *"Jollof rice."* or *"Text me the ingredients for pancakes."* / *"How do I cook pasta?"* | Uses stored library entries when one matches (6 seeded demo recipes). When the **LLM agent** is active and nothing matches, the agent generates the SMS itself (title, ingredients + short steps, spoken summary), the backend validates and stores it in the SMS information library (`source="llm_agent"`) for reuse, and sends it labelled `[ONECALL AI-generated info]`. When SMS is simulated or fails it says so honestly and reads the summary aloud. The scripted adapter (no LLM key) only uses stored entries. |
| **Government service guides** (driver's licence, passport, NIN, TIN, CAC) | *"I need a drivers license."* / *"I need to renew my passport."* / *"Register my business name."* | Always-on personal-assistant answers from a curated library of 7 Nigerian government service guides (`government_services`: FRSC new/renewal, NIS new/renewal, NIMC NIN, FIRS TIN, CAC business name). ONECALL gives the plain-language summary, agency and first document, then — on *"text me the checklist"* — texts the documents, first steps and official portal URL labelled `[ONECALL guide]`, or just the official link with `send_official_link_sms`. Fees/amounts are never invented (the guide tells the caller to confirm on the official portal); no payment details are requested. Curated guides, not an official government feed. |
| **Directions & tracking links by SMS** | *"Please text me the directions."* / *"Text me the tracking link."* | Once a provider has accepted, `send_directions_sms` texts a Google Maps directions link (from the service location to the provider), a map pin and the provider's address; `send_tracking_link_sms` texts the booking's tracking link. Before a provider is assigned/accepted the agent says so honestly and sends nothing. Delivery status (`sent` / `simulated` / `failed`) is reported truthfully; if not sent the agent reads the address/link aloud. |
| **Text details during a call** | Caller texts *"24 Herbert Macaulay Way, Yaba, Lagos"* to the ONECALL number mid-call, then says *"I've texted you the address."* | `POST /twilio/sms` (Twilio Messaging webhook, signature validated when `TWILIO_AUTH_TOKEN` is set) stores the SMS in `sms_messages`, links it to the caller's active non-demo call/conversation, appends a `caller_sms` event the LLM sees as *"[SMS the caller just sent to ONECALL] …"*, and replies with a confirmation TwiML. The `get_caller_messages` tool lets the agent pull recent texts on demand (e.g. to capture a location from a long address). SMS content is treated as untrusted data. |
| **Personal-assistant memory** | *"Use my last location."* on a later call; *"Any update on my booking?"* from any call | The caller's last service location is saved on `callers` (`saved_location_text/lat/lon`) and reused when they say "same place" / "last location". Booking updates fall back to the caller's most recent booking even from a new call. |

### Demo Mode — try everything without a phone

`/demo` (API: `/api/demo/*`, enabled when `DEMO_MODE=true`, the default) is a first-class demo console
that drives the **real backend** — same orchestrator, tools, approval gates, dispatch engine,
provider portal and operations dashboard:

- **Guided scenarios** (one click, server-side): Roadside rescue · Electrician at Yaba · Provider
  declines → fallback · Location correction · Emergency (simulated) · One call, two needs · Talk to
  GTBank customer support · Recipe by SMS · Renew my passport · Driver's licence guide · Directions
  by SMS · Text a long address mid-call. Each returns the full caller/ONECALL/provider transcript
  and what the database now holds.
- **Interactive call simulator**: start a synthetic call, type as the caller (with quick-reply
  chips) or switch to **Text ONECALL** to simulate an SMS arriving mid-call (stored, linked to the
  call and shown in the live state panel), watch the live backend state (booking, pending offer,
  incident, notifications, inbound texts), and act as the provider — *Provider accepts* / *Provider
  declines* go through the real `accept_offer`/`decline_offer` engine and show up in `/provider`
  and `/ops`. Demo Mode texts are simulated and never sent to Twilio.
- **Safety**: demo calls use fictional `+1 555 01xx` numbers and `direction="demo"`; demo sessions
  get their own orchestrator + sender so they **never send a real SMS**; any live emergency/routing
  handoff requested by the agent is **suppressed** (no real dialling) and noted in the transcript.
  Set `DEMO_MODE=false` to remove the endpoints (they then return 404).

**Safety defaults:** live emergency/routing connections only activate with explicit operator configuration (live mode + valid E.164 destinations + Twilio REST credentials + `TWILIO_PHONE_NUMBER`). Nothing dials out in the default configuration. Responder TwiML and status callbacks are protected by per-entity HMAC tokens; the seeded demo directory/recipe content is fictional and labelled.

### Three connected interfaces (all backed by real API data)

- **`/demo` — Demo Mode console** — guided scenarios + interactive in-browser call simulator with
  live backend state panel (no phone/Twilio required; synthetic calls; never sends real SMS or dials).
- **`/` — Caller landing & tracking** — value proposition, illustrative call flow, live service
  catalogue, trust rules, booking lookup, demo console link. **`/track/[id]`** shows live status, provider, ETA, quote,
  event timeline and self-service cancellation.
- **`/provider` — Provider portal** — login, profile/services, availability switch, incoming offers
  with live countdown, accept (with ETA) or decline, active jobs with next-step status buttons, job
  history.
- **`/ops` — Operations dashboard** — overview stats, live/recent calls, dispatch activity,
  service-request list + detail (offers, immutable timeline, cancel), emergency incidents
  (`SIMULATED ESCALATION` badge, acknowledge/close), provider directory with verification actions,
  and audit trail. Live updates arrive over WebSocket with polling fallback.

## What makes it different

1. **The caller does not need to know who to call.** They describe the problem; ONECALL coordinates
   the solution.
2. **ONECALL follows through.** It does not stop at recommending a provider — it obtains the quote,
   gets approval, sends the offer, waits for acceptance, falls back on decline/timeout, and notifies.
3. **The backend enforces truth.** A non-emergency booking cannot be sent without recorded caller
   approval of the named provider and amount; a provider is never described as accepted unless the
   portal wrote that database event. A deterministic reply guard (and the emergency workflow running
   before the LLM) protects against hallucination and prompt drift.

## Verification status (2026-12-23)

| Check | Result |
| --- | --- |
| Backend test suite (`pytest -q`) | **184 passed**, 0 failed (126 s, 2026-12-23) — Python 3.12.10, SQLite |
| Frontend production build (`npm run build`) | **Compiled successfully**; TypeScript check passed (Next.js 16.5.3), 7 routes incl. `/demo` |
| Alembic migration on a fresh database + seed | Applied to head `a7c4d2e9f1b3`, 19 demo providers / 21 demo users / 7 government guides created |
| Live browser walkthrough (Chromium against running uvicorn + Next.js) | Landing, `/ops` (overview, dispatch detail, emergencies), `/provider` (login → offer → **Accept job** → active job), `/track/[id]`, `/demo` — all rendering real backend data |
| Live WebSocket run against running uvicorn | Roadside, electrician (+ accept + ETA), emergency, towing decline → fallback → accept → complete, sweeper timeout fallback — all worked |
| Demo Mode (`/demo`) | Guided scenarios incl. "Roadside rescue" and "Text a long address mid-call" run and rendered in Chromium; interactive simulator "Text ONECALL" mode verified (text linked to call, assistant used the address, live backend state showed it); 18 dedicated tests |
| **Not yet verified here** | A real Twilio PSTN call (no Twilio credentials/number in this environment), hosted-LLM live calls (tested with a fake client; no API key here), PostgreSQL/PostGIS SQL path (no Docker/Postgres available; SQLite tested), Docker Compose build/run, real SMS delivery |

Details and exact gaps: [`docs/testing.md`](docs/testing.md) · [`docs/dev-log.md`](docs/dev-log.md).

## Quick start (local, no Docker, no credentials)

Prerequisites: **Python 3.11+** (tested 3.12) and **Node 22.13+** (tested 24).

### 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1            # Linux/macOS: . .venv/bin/activate
pip install -r requirements-dev.txt
python -m app.seed                      # SQLite at backend/data/onecall.db + demo providers/accounts
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

### 2. Frontend

```powershell
cd frontend
npm install
"NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000" | Out-File -Encoding ascii .env.local   # dev cross-origin API
npm run dev                              # http://localhost:3000
```

Open **http://localhost:3000**. The default run uses SQLite, the labelled **scripted** dialogue
adapter (no API key needed) and **simulated** notifications. To use the hosted LLM, set
`OPENAI_API_KEY` (+ optional `OPENAI_BASE_URL`, `LLM_MODEL`) in `backend/.env` — `LLM_MODE=auto` picks
it up automatically.

### Demo accounts

Created by `python -m app.seed` (password = `DEMO_PASSWORD`, default **`OneCall-Demo-2027!`**):

| Portal | Email | Notes |
| --- | --- | --- |
| Operations dashboard `/ops` | `ops@onecall.demo` | operations role (`admin@onecall.demo` is admin) |
| Provider portal `/provider` | `lekki.motorcare@onecall.demo` | Lekki Motorcare (Demo) — first choice for Lekki-Epe breakdowns |
| Provider portal `/provider` | `ajah.mechanics@onecall.demo` | Ajah Express Mechanics (Demo) — fallback provider |
| Provider portal `/provider` | `powerfix.electricians@onecall.demo` | Lekki PowerFix Electricians (Demo) |
| Provider portal `/provider` | `yaba.volt@onecall.demo` | Yaba Volt Electric (Demo) |
| Provider portal `/provider` | `lekki.towing@onecall.demo` / `ajah.towing@onecall.demo` | Towing providers |

Every demo provider has an account named `<login>@onecall.demo`; see `backend/app/seed.py`.

### Try the voice flow without a phone

Speak the Conversation Relay WebSocket protocol exactly like Twilio does:

```bash
python infrastructure/scripts/simulate_call.py --scenario roadside
# scenarios: roadside, electrician, multi_intent, emergency, fallback
```

Then open a second terminal or browser to `/provider` and accept the offer within 45 seconds (or
watch it fall back to Ajah Express Mechanics automatically), and watch `/ops` update live.

### Run the tests

```bash
cd backend && python -m pytest -q          # 184 tests
cd frontend && npm run typecheck && npm run build
```

## Connecting a real Twilio phone call

Full walkthrough in [`docs/deployment.md`](docs/deployment.md) §3. In short:

1. In the Twilio Console, accept the **Predictive and Generative AI/ML Features Addendum**
   (Voice → Settings → Privacy & Security) and have a voice-capable phone number.
2. Expose the backend publicly with HTTPS/WSS (VPS with TLS, or `ngrok http 8000` for local demos).
3. In `backend/.env` (or root `.env` for Docker):

   ```dotenv
   PUBLIC_BASE_URL=https://your-public-host
   TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   TWILIO_PHONE_NUMBER=+1XXXXXXXXXX
   TWILIO_VALIDATE_SIGNATURES=true
   OPENAI_API_KEY=sk-...        # optional — enables the hosted LLM; otherwise scripted adapter
   ```

4. Point the phone number's **Voice webhook (HTTP POST)** to `https://your-public-host/twiml`.
   `/twiml` returns `<Connect><ConversationRelay url="wss://your-public-host/ws/relay" ...>`; Twilio's
   `X-Twilio-Signature` is validated on the webhook and on the WebSocket upgrade.
5. Call the number. Open `/ops` and `/provider` to watch the call, approve flow and provider
   acceptance.

**Why Conversation Relay and not Agent Connect?** Twilio Agent Connect (`twilio-agent-connect`) is
middleware on top of Conversation Relay plus Conversation Orchestrator/Memory resources that require
extra provisioned Twilio configuration. Conversation Relay is explicitly accepted by the hackathon
rules, keeps latency and conversation state fully under our control, and is testable offline over a
standard WebSocket. The orchestrator is structured so TAC could wrap the same
`Orchestrator.handle_turn` later if desired. See [`docs/architecture.md`](docs/architecture.md) §7.

## Production deployment

```bash
cp .env.example .env      # fill PUBLIC_BASE_URL, JWT_SECRET, POSTGRES_PASSWORD, Twilio/LLM keys
docker compose up -d --build
curl -fsS http://127.0.0.1:8080/api/health
```

The stack is `db` (PostGIS 16) + `backend` (Alembic migrate → seed → uvicorn, single worker) +
`frontend` (Next.js standalone) + `nginx` (one origin: `/`, `/api/`, `/twiml`, `/voice/`, `/ws/`).
Put TLS in front (Caddy, certbot-nginx, or a cloud load balancer) — Twilio needs HTTPS/WSS.
Step-by-step VPS notes (including Oracle Cloud Always Free), backups, monitoring and troubleshooting
are in [`docs/deployment.md`](docs/deployment.md). Docker was not available in the build environment,
so the images/Compose file are provided but not yet built here.

## Architecture at a glance

```
Caller ──phone──► Twilio Conversation Relay ──WSS /ws/relay──► ONECALL backend (FastAPI)
                                                                   │
                 ┌─────────────── agent/orchestrator.py ─────────────┐
                 │ 1. deterministic emergency rules (no LLM)         │
                 │ 2. hosted LLM tool-calling  ⇄  scripted adapter   │
                 │ 3. reply truth & safety guard                     │
                 └───────────────────────┬────────────────────────────┘
                                         │ 30 typed tools (Pydantic validated)
             providers.py (PostGIS / haversine) · dispatch.py (state machine, offers,
             fallback, events) · emergency.py + emergency_connect.py (live transfer/bridge,
             incidents) · call_routing.py (directory) · knowledge.py (SMS info) ·
             government.py (curated guides) · inbound_sms.py (caller texts mid-call) ·
             notifications.py · audit.py
                                         │
       PostgreSQL + PostGIS  ·  Twilio SMS  ·  EventHub ──WS /ws/events──► Next.js (/ops, /provider, /track)
```

- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, `openai` SDK (any
  OpenAI-compatible endpoint), `twilio`.
- **Database:** PostgreSQL 16 + PostGIS in production; SQLite for dev/tests. 20 tables including
  `providers`, `provider_services`, `service_requests`, `quotes`, `bookings`, `provider_offers`,
  `dispatch_events` (immutable), `emergency_incidents`, `notifications`, `calls`, `conversations`,
  `conversation_events`, `callers` (saved-location memory), `directory_contacts`, `call_routes`,
  `government_services`, `sms_messages`, `knowledge_sources`, `audit_events`.
- **Frontend:** Next.js 16 (App Router, standalone), React 19, TypeScript, Tailwind CSS 4 —
  dark-navy/teal design tokens, responsive, accessible labels/switches/tabs, reduced-motion support.
- **Booking lifecycle:** `DRAFT → PENDING_CALLER_APPROVAL → APPROVED → OFFERED_TO_PROVIDER →
  PROVIDER_ACCEPTED → PROVIDER_EN_ROUTE → PROVIDER_ARRIVED → IN_PROGRESS → COMPLETED` (plus
  `CANCELLED`, `REJECTED`, `EXPIRED`); invalid transitions rejected; every step logged.
- **Provider ranking:** verified + active + available + within service radius, scored by distance,
  rating and capped completed jobs.
- **Emergency workflow:** deterministic regex detection → approved non-diagnostic guidance with
  **112** → incident created (`simulated=true`) → human escalation event → operator
  acknowledge/close in `/ops`. Never blocked by provider search, payment or ranking.

Deep dive: [`docs/architecture.md`](docs/architecture.md) — diagrams, data model, tool catalogue,
WebSocket protocol, design decisions, how to add new service categories.

## Repository layout

```
.
├── backend/
│   ├── app/
│   │   ├── agent/          rules, tools (30), llm_agent, scripted adapter, orchestrator + guard
│   │   ├── api/            auth, provider, ops, caller, voice, relay (Conversation Relay WS), sms, government, health
│   │   ├── services/       providers, dispatch, emergency, emergency_connect, call_routing,
│   │   │                   knowledge, government, inbound_sms, location, notifications, audit
│   │   ├── voice/          TwiML builders, signature validation, handoff_flow, telephony client
│   │   ├── main.py · config.py · context.py · models.py · enums.py · security.py · twilio_rest.py
│   │   ├── events.py · sweeper.py · seed.py · database.py · timeutil.py
│   ├── alembic/            migrations: initial schema + live connections/routing/knowledge + government/inbound SMS/caller memory
│   ├── tests/              184 pytest tests (incl. live transfer & bridge handoff tests + E2E + personal assistant)
│   ├── Dockerfile · requirements.txt · requirements-dev.txt · pytest.ini · alembic.ini
├── frontend/
│   ├── src/app/            / (landing), /demo (Demo Mode), /track/[id], /provider, /ops, globals.css
│   ├── src/components/     CallerTracking, DemoConsole, ProviderPortal, OpsDashboard, shared UI, icons
│   ├── src/lib/            types, API client, formatting, polling/live-WS/session hooks
│   ├── Dockerfile · package.json · tsconfig.json · next.config.ts · postcss.config.mjs
├── infrastructure/
│   ├── nginx/onecall.conf
│   └── scripts/simulate_call.py     drive a Conversation Relay call without Twilio
├── docs/                   architecture · security · deployment · demo-script · testing · dev-log · devpost-submission
├── docker-compose.yml · .env.example · LICENSE (MIT) · README.md
```

## API overview

| Area | Endpoints |
| --- | --- |
| Voice (Twilio) | `POST /twiml`, `POST /twiml/connect-action` (handoff), `POST /twiml/dial-action` (signed), `GET/POST /twiml/responder` (token), `POST /voice/connect-status` (token), `POST /voice/status`, `POST /twilio/sms` (inbound SMS, signed), `WS /ws/relay` |
| Live events | `WS /ws/events?token=<JWT>` (ops/admin all events; providers only their own) |
| Auth | `POST /api/auth/login`, `GET /api/auth/me` |
| Provider portal (`provider` role) | `GET /api/provider/profile`, `PATCH /api/provider/availability`, `GET /api/provider/offers`, `POST /api/provider/offers/{id}/accept`, `POST /api/provider/offers/{id}/decline`, `GET /api/provider/jobs`, `POST /api/provider/jobs/{id}/status` |
| Operations (`operations`/`admin`) | `GET /api/ops/overview`, `/bookings`, `/bookings/{id}`, `POST /bookings/{id}/cancel`, `/incidents`, `POST /incidents/{id}/acknowledge`, `POST /incidents/{id}/close`, `/providers`, `POST /providers/{id}/verification`, `/calls`, `/events`, `/audit`, `GET /directory`, `PATCH /directory/{id}`, `GET /routes`, `GET /knowledge`, `GET /government`, `GET /sms` |
| Caller (public, capability URL) | `GET /api/caller/catalog`, `GET /api/caller/bookings/{booking_id}`, `POST /api/caller/bookings/{booking_id}/cancel` |
| Government guides (public) | `GET /api/government/services`, `GET /api/government/services/{id}` |
| Demo Mode (`DEMO_MODE=true`) | `GET /api/demo/scenarios`, `POST /api/demo/scenarios/{id}/run`, `POST /api/demo/sessions`, `POST /api/demo/sessions/{id}/messages`, `POST /api/demo/sessions/{id}/text`, `POST /api/demo/sessions/{id}/provider-action`, `POST /api/demo/sessions/{id}/end` |
| Health | `GET /api/health`, `GET /healthz`, interactive docs at `/api/docs` |

## Configuration

All settings are environment variables (see [`.env.example`](.env.example) for the annotated list).
The essentials:

| Variable | Purpose | Default |
| --- | --- | --- |
| `DATABASE_URL` | SQLAlchemy URL (`sqlite:///./data/onecall.db` dev; Compose builds a PostgreSQL URL) | SQLite file |
| `PUBLIC_BASE_URL` | Public HTTPS origin used for TwiML URLs, WebSocket URL, tracking links, signature validation | `http://localhost:8000` |
| `JWT_SECRET` | Signs portal JWTs (≥ 32 random chars in production) | dev placeholder |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | Voice webhooks + SMS; auth token also enables signature validation | empty |
| `TWILIO_VALIDATE_SIGNATURES` | Validate `X-Twilio-Signature` on `/twiml`, `/voice/status`, `/ws/relay` | `true` (active only when auth token set) |
| `TWILIO_TTS_PROVIDER`, `TWILIO_VOICE`, `TWILIO_TRANSCRIPTION_PROVIDER`, `TWILIO_LANGUAGE`, `TWILIO_WELCOME_GREETING` | Conversation Relay voice settings | `Google`, `en-US-Chirp3-HD-Aoede`, `Deepgram`, `en-US` |
| `LLM_MODE` | `auto` \| `scripted` \| `openai` | `auto` |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL` | Hosted LLM (any OpenAI-compatible chat-completions endpoint) | empty / `gpt-4o-mini` |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_TOOL_ITERATIONS` | Tool-loop limits; timeout falls back to scripted adapter | `8`, `6` |
| `OFFER_TIMEOUT_SECONDS`, `SWEEPER_INTERVAL_SECONDS` | Provider acceptance window and fallback sweeper cadence | `45`, `2` |
| `DEMO_PASSWORD`, `SEED_DEMO_DATA` | Password for seeded demo accounts; set `SEED_DEMO_DATA=false` to skip demo data | `OneCall-Demo-2027!`, `true` |
| `DEMO_MODE` | Exposes `/api/demo/*` and the `/demo` page (guided scenarios + in-browser call simulator). Demo sessions never send real SMS and never place calls. Set `false` to remove the endpoints | `true` |
| `TWILIO_API_KEY`, `TWILIO_API_SECRET` | Twilio REST via API Key (preferred; needs `TWILIO_ACCOUNT_SID` + `TWILIO_PHONE_NUMBER`). `TWILIO_AUTH_TOKEN` remains required for `X-Twilio-Signature` validation | empty |
| `EMERGENCY_CONNECT_MODE`, `EMERGENCY_DESTINATION_NUMBERS`, `EMERGENCY_DESTINATION_LABEL` | Live emergency connection: `simulated` (default) \| `transfer` (reroute caller) \| `bridge` (call destination on caller's behalf and join). Comma-separated E.164 destinations, tried in order; live only with Twilio REST credentials + phone number. Only use destinations you are authorised to call | `simulated`, empty, `emergency services` |
| `CALL_ROUTING_MODE` | Directory call routing to business/support lines: `simulated` (default; reads the number) \| `transfer` \| `bridge` | `simulated` |
| `CORS_ORIGINS` | Comma-separated allow-list for cross-origin browser access (empty = same-origin only) | localhost dev origins |
| `RATE_LIMIT_PER_MINUTE`, `LOGIN_RATE_LIMIT_PER_MINUTE` | Per-IP in-process limits | `600`, `20` |

## Testing

```bash
cd backend && python -m pytest -q     # 184 tests: rules, providers, state machine, dispatch/fallback,
                                      # scripted dialogue, emergencies, LLM tool loop + misbehaving-LLM
                                      # guard, live emergency transfer/bridge, directory routing transfer/
                                      # bridge, SMS knowledge, government guides, SMS links, inbound SMS,
                                      # personal-assistant memory, signatures, RBAC/IDOR, notifications,
                                      # Relay WS, REST, E2E
```

Full inventory, mapping to the hackathon testing strategy, and what is not covered offline:
[`docs/testing.md`](docs/testing.md).

## Safety, trust and security

- Emergency detection and guidance are deterministic and run **before** the LLM; escalations are
  simulated and always labelled; no emergency agency is ever contacted.
- Non-emergency bookings require explicit approval of the provider and quoted amount, enforced in the
  backend; duplicate prevention via idempotency and unique constraints; immutable event log.
- Twilio webhook/WebSocket signatures validated; JWT auth with RBAC (`admin`, `operations`,
  `provider`); provider scoping prevents IDOR; caller tracking uses unguessable capability URLs and a
  masked public projection; scrypt password hashing; rate limiting; security headers; audited
  logins/actions; secrets only via environment.
- Demo data is clearly labelled everywhere; no real provider partnerships are implied.

Threat model, controls and the production hardening checklist: [`docs/security.md`](docs/security.md).

## Demo script & submission

[`docs/demo-script.md`](docs/demo-script.md) contains the reproducible demonstrations — live call
roadside rescue, home services, simulated emergency, provider failure/fallback, Demo Mode in the
browser, government guides, SMS directions/tracking links, and texting a long address mid-call —
plus the three-minute video storyboard and the submission checklist with honest status. A Devpost
description draft is in [`docs/devpost-submission.md`](docs/devpost-submission.md).

### Submission status at a glance

- ✅ Working application (voice protocol, 30 tools, dispatch engine, provider portal, operations
  dashboard including live connections/routing/knowledge, caller tracking, government guides,
  SMS directions/tracking links, texts during a call, personal-assistant memory, Demo Mode,
  184 automated tests, Docker/Compose/Nginx, docs, MIT license)
- ✅ **Public GitHub repository:** <https://github.com/Enendugodwin/onecall> (MIT, `main` pushed 2026-12-23; no secrets/databases tracked).
- ☐ **Needs accounts/infrastructure (not done here):** connect a
  real Twilio number and test live calls, deploy the Compose stack to a public VPS with TLS, record
  and upload the under-3-minute YouTube demo, submit on Devpost, request the promo credit before the
  deadline.

## Known limitations

- Location capture resolves a 16-place Lagos gazetteer (demo areas); unknown addresses are asked
  again. Swap `app/services/location.py` for a real geocoder.
- Emergency escalation is simulated by default. Live **transfer** / **bridge** modes are implemented
  and protocol-tested with a fake Twilio telephony client; they only activate when an operator sets
  the mode, authorised destinations and Twilio REST credentials. Seeded directory contacts and
  recipe content are fictional demo data (placeholder numbers in the reserved +1 555 0100–0199
  range); update them before enabling live call routing. A real emergency-dispatch integration
  still requires authorised agency/telecom agreements.
- The scripted adapter supports one active service request plus queued informational intents; the
  hosted-LLM path is more flexible.
- In scripted mode (no LLM key) the SMS information library is lookup-only: unknown dishes return
  the list of stored recipes. Generating new SMS content on demand requires the hosted LLM agent
  (`OPENAI_API_KEY`).
- Demo Mode endpoints (`/api/demo/*`, `/demo`) are public while `DEMO_MODE=true`; they can only
  create synthetic calls/bookings and never send real SMS or dial out, but set `DEMO_MODE=false` for
  a production launch.
- Government guides are **curated public-information summaries** (reviewed December 2026), not an
  official government feed; requirements, fees and timelines can change and every reply/SMS tells
  the caller to confirm on the official portal. No payment is ever taken and no fee amounts are
  hard-coded. For real inbound SMS (`POST /twilio/sms`) configure the Messaging webhook on the
  Twilio number (and `TWILIO_AUTH_TOKEN` for signature validation).
- Single uvicorn worker with an in-process live-event hub and in-memory rate limiter (suitable for a
  small VPS; scale-out notes in `docs/architecture.md`).
- PostgreSQL/PostGIS SQL path, live Twilio audio, hosted-LLM behaviour and the Docker images still
  need a verification pass on real infrastructure.

## License

[MIT](LICENSE) © 2026 ONECALL contributors.
