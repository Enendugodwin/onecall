# ONECALL — Development Log

## 2026-12-23 (later) — Demo Mode + LLM-generated SMS information

### Completed

- **Demo Mode** (`DEMO_MODE=true` by default): new `/api/demo/*` router (`app/api/demo.py`, mounted
  only when enabled) and `app/services/demo.py`.
  - **8 guided scenarios** run server-side through the real orchestrator/tools: Roadside rescue,
    Electrician at Yaba, Provider declines → fallback, Location correction, Emergency (simulated),
    One call two needs, Talk to GTBank customer support, Recipe by SMS. Each returns the full
    transcript and a public-safe summary (booking/offers, incident, route, notifications, suppressed
    handoff).
  - **Interactive simulator**: `POST /api/demo/sessions` (fictional `+1 555 01xx` caller, synthetic
    `Call` with `direction="demo"`, `to_number="demo-mode"`), `POST /sessions/{id}/messages`,
    `POST /sessions/{id}/provider-action` (accept/decline through the real dispatch engine using the
    offer's provider identity), `POST /sessions/{id}/end`.
  - **Safety rails**: demo sessions use a dedicated orchestrator whose sender is `DemoModeSender`
    (records `simulated`, never calls Twilio SMS even when configured); any `pending_handoff` from
    live emergency/routing modes is popped, stored as `demo_suppressed_handoff`, recorded as a system
    event and returned to the UI — no real dialling. Demo calls appear in `/ops` marked *Demo Mode*;
    `health.demo_mode` reports the flag.
- **Frontend `/demo`** (`DemoConsole.tsx`): Twilio-console-styled interactive demo — guided scenario
  list with Run buttons, phone-style transcript with quick replies, provider offer box with
  "Provider accepts / declines", live backend-state panel (booking badge, tracking link, incident
  with simulated label, notifications with simulated status, suppressed-handoff notice). Linked from
  the header nav ("Interactive demo"), footer and the landing hero CTA. Graceful "Demo Mode is
  disabled on this server" state on 404.
- **LLM-generated SMS information**: `knowledge_sources.source` column (migration
  `fdd7fc04f4db`, `server_default='seed'`). `send_information_sms` now accepts `title`, `sms_body`
  and `summary`; when no stored entry matches, the LLM agent drafts them, the backend validates
  (≥ 25 chars, ≤ 600 truncated, summary derived if missing), stores the entry with
  `source="llm_agent"` and unique slug, and sends it labelled `[ONECALL AI-generated info]`. Stored
  entries always take priority; generated entries are reused by later calls including scripted mode;
  System prompt rule 13 rewritten (generate safe practical content only; no medical/legal/financial/
  emergency/dangerous content; honest delivery reporting). `/ops → Directory` shows an
  `AI-GENERATED` chip.
- **Tests:** 162 passing (`test_demo_mode.py` 13 new; `test_knowledge_sms.py` 8 → 12; others
  unchanged). Frontend `npm run build` passes with 7 routes (`/demo` added). Dev DB migrated to
  `fdd7fc04f4db`.

### Still outstanding

- Twilio: waiting for `TWILIO_ACCOUNT_SID` (and optionally `TWILIO_AUTH_TOKEN`) to use the API key
  already supplied; test number +234 813 901 6512 noted. No tunnel tool installed yet
  (`cloudflared`/`ngrok` absent) — install when configuring the number webhook.
- No real Twilio call or SMS delivered yet.

## 2026-12-23 — Live connections, directory routing, SMS information, Twilio-style console

### Completed

- **Live emergency connection (opt-in):** `connect_emergency_services` tool + `emergency_connect`
  state machine; Conversation Relay `end` handoff with `handoffData` → `/twiml/connect-action`
  serves `<Dial><Number>…` (transfer = reroute caller's live call) or places an outbound call on the
  caller's behalf and joins both parties in a conference bridge (`/twiml/responder` token-protected
  contextual announcement, `/voice/connect-status` callbacks, failure redirect to a 112 message,
  hang-up cancels a ringing outbound leg). Incident `connect_mode`/`connect_status`/destination
  (masked) exposed in the API and dashboard; simulated default unchanged.
- **Contact directory & call routing:** `directory_contacts` + `call_routes` tables, alias-scored
  lookup, `search_directory` / `route_call_to_contact` tools; transfer or outbound bridge via the
  same handoff plumbing with `kind: "route"`; default `simulated` reads the stored number honestly;
  ops API `GET /api/ops/directory`, `PATCH /api/ops/directory/{id}` (E.164 validated, audited),
  `GET /api/ops/routes`. Seeded demo entries: GTBank Customer Support (Demo), Demo Telecom Customer
  Care (Demo), Demo Health Clinic Yaba (Demo) with fictional `+1 555 01xx` numbers.
- **SMS knowledge library:** `knowledge_sources` table, six demo recipes (Jollof Rice, Nigerian
  Fried Rice, Egusi Soup, Pancakes, Beans Porridge, Tomato Stew) with summary + SMS body and
  `send_information_sms` tool; scripted dialogue handles "I want to cook a meal" → choose → send,
  direct requests, and reports delivery honestly (`sent` / `simulated` / `failed`); ops API
  `GET /api/ops/knowledge`.
- **Twilio REST via API Key:** new `app/twilio_rest.py`; `TWILIO_API_KEY` + `TWILIO_API_SECRET` +
  `TWILIO_ACCOUNT_SID` now drive SMS, outbound bridge calls and live-mode eligibility; Auth Token
  still required for `X-Twilio-Signature` validation.
- **Console GUI redesigned to match the Twilio Console (1console.twilio.com):** light dotted canvas,
  white rounded cards, deep-navy bold headings with blue-gradient accent, Twilio-red circular logo
  mark, blue primary actions, Inter font, slim white icon rail with red active indicator for `/ops`
  (Overview, Dispatch, Emergencies, Providers, Directory, Audit) plus white top bar; provider portal,
  login pages, caller tracking and landing page restyled with the same theme; new Directory tab
  (call routes, contact directory, SMS information library) and live-connection state on emergency
  cards. Verified in Chromium via the in-app browser.
- **Migration:** `8603f9bbc6bd_live_connections_and_sms_knowledge.py` (new tables/columns,
  `server_default='simulated'` for existing rows). Dev SQLite DB was recreated from migrations
  (`AUTO_CREATE_TABLES`-created databases lack `alembic_version`, so `alembic upgrade` on them fails —
  fresh setup should run `alembic upgrade head` then `python -m app.seed`).
- **Tests:** 145 passing (new: `test_emergency_connect.py` 9, `test_call_routing.py` 12,
  `test_knowledge_sms.py` 8, API-key config test + tool registry now 23 tools). Frontend build passes.

### Twilio configuration status

- Received from the user: Twilio API Key SID + client secret (stored only in `backend/.env`, which
  is git-ignored; shared in chat — rotate when convenient) and a test phone number
  (+234 813 901 6512).
- **Blocked on:** `TWILIO_ACCOUNT_SID` (AC…) — an API key cannot list accounts/numbers (Twilio
  returns 70004), so no number can be inspected or webhook configured yet. `TWILIO_AUTH_TOKEN`
  optional (needed for webhook signature validation). A public HTTPS/WSS tunnel (cloudflared/ngrok)
  is also needed for Twilio to reach the local backend; none is installed yet.
- Next once the Account SID arrives: list phone numbers, set `TWILIO_PHONE_NUMBER` + `PUBLIC_BASE_URL`
  (tunnel), configure the number's voice webhook to `https://<tunnel>/twiml` via the Twilio API,
  restart backend, place one test call; verify SMS with the verified caller ID rules of the account.

### Known limitations (new)

- Seeded directory entries and recipes are demo content (placeholder numbers, demo recipes); update
  directory contacts before enabling live routing. The `(Demo)` placeholder numbers are in the
  reserved +1 555 0100–0199 range and will not connect.
- Without `TWILIO_AUTH_TOKEN`, webhook/WebSocket signature validation stays off (API keys cannot
  validate signatures).

## 2026-12-22 — Initial implementation (Phase 1–4 vertical slices)

Starting point: empty workspace (`C:\Users\user\Documents\Default Project\Future`). Tooling present:
Python 3.12.10, Node 24.22.3, npm 11.19, git 2.55; **no Docker engine**, no Twilio/LLM credentials in
the environment, no running PostgreSQL. Twilio Conversation Relay / Agent Connect docs were checked
(current docs updated 2026-11/12) and package versions verified from PyPI/npm.

### Completed

**Backend (FastAPI, modular monolith)**

- Configuration (`app/config.py`), SQLAlchemy 2 models (16 tables), Alembic initial migration (enables
  PostGIS on PostgreSQL), SQLite dev/test support, seed data for 19 fictional Lagos demo providers
  and 21 demo accounts.
- Deterministic engine: provider discovery/ranking (PostGIS on PostgreSQL, haversine on SQLite),
  booking state machine with immutable `dispatch_events`, caller-approval gating, idempotency,
  provider accept/decline, timeout expiry + fallback chain, cancellation, notifications (Twilio SMS
  or recorded simulated sender), audit trail, emergency incidents with simulated escalation.
- AI layer: deterministic emergency rules before the LLM; 19 validated tools; OpenAI-compatible
  tool-calling agent; labelled deterministic scripted adapter for no-key/offline/fallback operation;
  reply guard blocking false acceptance claims and enforcing emergency simulation disclosure;
  LLM failure/timeout fallback.
- Twilio Voice: `/twiml` returning `<Connect><ConversationRelay>`, `/twiml/connect-action`,
  `/voice/status`, Conversation Relay WebSocket `/ws/relay` (setup, partial prompts, interrupt, DTMF,
  error handling, reconnect, hang-up cleanup), webhook + WebSocket signature validation.
- REST APIs: auth/JWT/RBAC, provider portal, operations dashboard, public caller tracking/cancel/
  catalog, health; WebSocket live events `/ws/events` with role filtering; rate limiting (login
  bucket + general bucket, preflight/health excluded), security headers, CORS allow-list.
- Background sweeper for expired offers.

**Frontend (Next.js 16, React 19, TypeScript, Tailwind CSS 4)**

- Landing/caller page (value proposition, illustrative call flow, live service catalogue, trust
  rules, booking lookup, portal links).
- Caller tracking page `/track/[id]` with status, provider, ETA, quote, event timeline and
  self-service cancel.
- Provider portal `/provider`: login, profile/services, availability switch, incoming offers with
  live countdown, accept (ETA) / decline, active jobs with next-step status buttons, history, live
  WebSocket updates + polling fallback.
- Operations dashboard `/ops`: overview stats, live/recent calls, dispatch activity, service request
  list + detail (offers, timeline, cancel), emergencies with acknowledge/close and simulation
  labelling, provider directory with verification actions, audit trail.
- Dark navy/teal design system, responsive layouts, semantic tabs/switches/labels, reduced-motion
  support.

**Infrastructure & documentation**

- `backend/Dockerfile`, `frontend/Dockerfile` (standalone output), `docker-compose.yml`
  (PostGIS + backend + frontend + nginx), `infrastructure/nginx/onecall.conf` (REST, TwiML, WS
  upgrades), `.env.example`, `.gitignore`, MIT `LICENSE`.
- `README.md`, `docs/architecture.md`, `docs/security.md`, `docs/deployment.md`,
  `docs/demo-script.md`, `docs/testing.md`, `docs/devpost-submission.md`, this log.

### Verification evidence

| Check | Result |
| --- | --- |
| Backend tests `pytest -q` | **115 passed**, 0 failed (104 s) |
| Frontend `npm run build` | Compiled successfully; TypeScript passed; routes `/`, `/ops`, `/provider`, `/track/[id]` |
| Alembic `upgrade head` on fresh SQLite file + `python -m app.seed` | Migration applied (`98f3febe3ed3`), seed created 19 providers / 21 users |
| Live browser run (uvicorn + Next.js started locally, Chromium via in-app browser) | Landing rendered with live catalog counts; ops login + overview + dispatch detail + emergencies rendered from real data; provider login → incoming offer (countdown) → **Accept job** → active job shown; tracking page showed *Provider accepted*, ETA and timeline; live WebSocket indicator "Live" |
| Live WebSocket script against running uvicorn | Roadside, electrician (accept + en route + caller hears acceptance), emergency, towing (decline → fallback → accept → complete) all worked; sweeper auto-expired an unanswered offer and sent offer #2 |
| Issues found via live run and fixed | JSON conversation state mutated in place wasn't persisted (fixed by copying on read/write); stale `booking.offers` relationship caused duplicate-offer constraint (query DB instead); rate limiter counted CORS preflights → 429 during browsing (OPTIONS and health now excluded, limit raised to 600/min); timeline didn't include request-level events (now includes same service request) |

### Decisions

- **Conversation Relay (direct) instead of Agent Connect.** Verified Agent Connect via docs and PyPI
  (`twilio-agent-connect` 2.8.0): it is middleware over Conversation Relay plus Conversation
  Orchestrator/Memory resources that need extra Twilio setup. Direct Conversation Relay satisfies the
  hackathon rules, keeps state/latency under our control, and is testable offline. The orchestrator
  can be wrapped by TAC later.
- **Direct Conversation Relay not Media Streams / Elastic SIP.** Lowest integration risk while still
  real-time and interruptible.
- **Scripted adapter as fallback and test double.** No LLM key was available; the adapter runs the
  same tools and gives a fully working offline demo. It is labelled as a local adapter in the
  dashboard/health output and docs.
- **SQLite tests + PostgreSQL/PostGIS production path.** PostGIS SQL is implemented in
  `search_providers` guarded by dialect; PostGIS extension created by the migration.
- **JWT in localStorage** for the portal SPAs (documented as a production hardening item).

### Outstanding work (blocked on accounts / infrastructure)

1. Create the public GitHub repository and push this commit (no remote was provided).
2. Twilio account setup: accept the Predictive/Generative AI addendum, get a number, configure the
   voice webhook to `https://<public-host>/twiml`, set `TWILIO_*` + `PUBLIC_BASE_URL` in `.env`, test
   real calls; request the promotional credit before the deadline.
3. (Optional but recommended) set `OPENAI_API_KEY` + `LLM_MODEL` to use the hosted LLM with tool
   calling; verify latency and phrasing on real calls.
4. Deploy with Docker Compose on a public VPS (Oracle Cloud Always Free fits), put TLS in front, run
   a PostgreSQL/PostGIS smoke test (`tests/test_providers.py` with `DATABASE_URL`), then load-test
   concurrent calls.
5. Record the under-3-minute YouTube demo (live call shown in the first 10–15 s) and submit on
   Devpost with the description from `docs/devpost-submission.md`.
6. Before a real public launch: remove/rotate demo credentials (`SEED_DEMO_DATA=false`), add
   MFA/SSO for operators, HttpOnly cookies, shared rate limiter, retention policy.

### Known limitations

- Location capture uses a Lagos gazetteer (16 places); unknown addresses are not geocoded — the
  agent asks again. Real geocoding is a drop-in replacement for `app/services/location.py`.
- Emergency escalation is simulated by design; no emergency agency integration exists.
- Demo providers, prices, ETAs, ratings and the clinic entry are fictional demonstration data.
- Single uvicorn worker; live events hub is in-process (polling fallback on frontends).
- The public caller tracking endpoint trusts the unguessable booking UUID (capability URL); rate
  limiting is per-IP in-process.
- Multi-intent support in scripted mode covers one service request plus queued information intents;
  the hosted-LLM mode is more flexible.
- Rate-limit buckets are in-memory and per-process.
