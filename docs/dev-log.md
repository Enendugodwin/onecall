# ONECALL — Development Log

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
