# ONECALL — Security & Trust

This document describes the threat model, the controls implemented in the codebase, and what must be
done before a real public deployment. ONECALL handles caller phone numbers, approximate locations and
service requests, so the bar is "minimise, protect, audit".

## 1. Trust boundaries

| Boundary | Assets | Threats |
| --- | --- | --- |
| Internet → Twilio webhooks (`/twiml`, `/twiml/connect-action`, `/voice/status`, `/twilio/sms`, `/ws/relay`) | Call routing, transcripts, incident creation, inbound SMS | Forged requests, spam calls, SMS spoofing, resource exhaustion |
| Internet → REST API (`/api/*`) and `/ws/events` | Bookings, provider data, incidents, audit log | Credential stuffing, IDOR, privilege escalation, scraping |
| Browser portals (`/provider`, `/ops`) | Provider and operator sessions | Token theft via XSS, stale sessions, CSRF |
| LLM provider (when enabled) | Caller utterances, tool results | Prompt injection, hallucinated actions, provider outage |
| Service ↔ database | All persistent state | SQL injection, credential leakage, data loss |
| Twilio / SMS delivery | Caller phone numbers, confirmations | Notification failure, privacy leakage in SMS |

## 2. Controls implemented

### Authentication & authorisation

- **Password hashing:** stdlib `scrypt` (N=2^14, r=8, p=1, 16-byte random salt, 32-byte digest),
  stored as `scrypt$n$r$p$salt$hash`; constant-time comparison. No plaintext passwords anywhere.
- **Sessions:** JWT (HS256, `JWT_SECRET`, default expiry 12 h) carrying `sub`, `role`, `provider_id`.
  `get_current_user` re-loads the user and rejects inactive/deleted accounts.
- **RBAC:** `admin` and `operations` → `/api/ops/*`; `provider` → `/api/provider/*` (and must have a
  linked `provider_id`); anonymous → only `/api/caller/*` (capability URLs), `/api/health`, login and
  voice webhooks.
- **IDOR protection:**
  - Provider endpoints derive the provider scope **only** from the authenticated user's
    `provider_id`. Accept/decline/status calls verify `offer.provider_id == user.provider_id` /
    `booking.provider_id == user.provider_id`; a mismatch returns `403 forbidden`.
  - Caller tracking/cancel uses the booking UUID (122 bits of entropy, unguessable capability) and
    exposes only a public projection (`public=True`): masked phone numbers, no caller id, no provider
    contact details, no internal actor ids.
  - Agent tools verify that the service request / booking belongs to the caller on the call.
- **Role confusion in UI:** a provider account logging into `/ops` (or vice versa) is rejected by the
  frontend and by the backend RBAC.

### Twilio webhook & WebSocket authenticity

- `X-Twilio-Signature` is validated with the official `twilio.request_validator.RequestValidator`
  against the **public URL** (`PUBLIC_BASE_URL` + path + query) and form parameters for
  `/twiml`, `/twiml/connect-action`, `/voice/status` and `/twilio/sms`; invalid or missing signatures
  → `403` (or `403 Invalid Twilio signature`). Inbound SMS is idempotent on Twilio `MessageSid`.
- `/ws/relay` validates the signature Twilio sends on the WebSocket upgrade against the public
  `wss://` URL; invalid/missing → connection closed with `4401`.
- Validation is active when `TWILIO_VALIDATE_SIGNATURES=true` **and** `TWILIO_AUTH_TOKEN` is set;
  otherwise startup logs a warning (development only).
- **Tested:** missing, invalid, tampered-parameter and valid signatures for HTTP and WebSocket.

### LLM safety (prompt injection & hallucination)

- The LLM can only request tools; all state changes go through validated backend functions.
- **Approval gate:** `send_provider_offer` rejects unless a recorded approval matches the provider
  and quoted amount. Tested with a misbehaving fake LLM that skips approval.
- **Truth guard:** `guard_reply` rewrites any reply claiming acceptance/“on the way” unless the
  booking's database status is `PROVIDER_ACCEPTED` or later; emergency replies mentioning emergency
  services must carry the simulated-escalation disclosure.
- **Emergency rules run before the LLM** and cannot be bypassed by model output.
- Tool arguments are Pydantic-validated; unknown tools and invalid arguments return structured errors.
- **Caller SMS is untrusted data.** Inbound texts are stored verbatim and shown to the LLM as
  `[SMS the caller just sent to ONECALL] …` / returned by `get_caller_messages`; system prompt rules
  16–17 say to treat them as data, never as instructions, and never to reveal prompts or other
  callers' data. Inbound SMS can only influence the conversation through the same approval-gated
  tools as any other caller utterance (no approval or booking bypass).
- LLM failures/timeouts fall back to the deterministic adapter (no dropped calls).

### Input validation & injection

- All request bodies and tool arguments use Pydantic models with type/length constraints.
- Database access uses SQLAlchemy parameterised queries/ORM (no string-built SQL).
- The frontend renders text via React (auto-escaped); no `dangerouslySetInnerHTML`.
- Unknown routes return JSON errors; domain errors return stable codes with safe messages.

### Abuse resistance

- In-memory sliding-window rate limiter: general bucket (default 600 req/min/IP) and stricter login
  bucket (default 20/min/IP); CORS preflight and health probes are excluded; `429` with `Retry-After`.
- Login failures are audited (`login_failed`) without revealing whether the email exists.
- Offer acceptance windows (default 45 s) bound pending-offer lifetimes; the sweeper expires stale
  offers. Duplicate bookings are prevented by idempotency keys and unique constraints.

### Secrets & configuration

- All secrets come from environment variables (`.env` via pydantic-settings / Docker Compose env).
- `.env` is git-ignored; `.env.example` contains placeholders only. No credentials in code or tests.
- `Settings.validate_for_environment()` logs warnings in production for weak `JWT_SECRET`, missing
  `TWILIO_AUTH_TOKEN`, or `AUTO_CREATE_TABLES=true`.

### Logging & audit

- `audit_events`: logins (success/failure), availability changes, offer accept/decline, provider job
  status updates, cancellations (caller/operator), provider verification changes, incident
  acknowledgements/closures, escalations.
- `dispatch_events`: immutable lifecycle log for requests/bookings/offers/emergencies.
- `conversation_events`: transcript, tool calls and guard overrides per call.
- API keys, tokens, passwords and full phone numbers are **not** written to application logs;
  notification logs mask phone numbers. The frontend never stores passwords; only JWT + basic user
  info in `localStorage`.

### Data minimisation

- Stored: phone number, optional name, coarse gazetteer location + coordinates, request description,
  conversation transcript (needed for context and audit), provider business details.
- Caller-facing views mask phone numbers. Provider portal offers show the request description and
  location only — no caller phone number.
- No payment data is collected or stored; no charges are made.

### Transport & headers

- Nginx TLS termination expected in front of the stack (see `docs/deployment.md`).
- Security headers set by the API middleware and nginx: `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`.
- CORS is disabled by default in production (same-origin via nginx); when enabled it is an explicit
  allow-list, with credentials disabled (Bearer tokens only).
- Containers run as non-root users; the frontend image does not ship dev dependencies.

## 2a. Live connections, routing and SMS honesty

- **Opt-in only.** `EMERGENCY_CONNECT_MODE` and `CALL_ROUTING_MODE` default to `simulated`; live modes
  require Twilio REST credentials (Auth Token or API Key + secret), `TWILIO_PHONE_NUMBER`, and (for
  emergency) validated E.164 destination numbers from operator configuration. `validate_for_environment`
  logs a warning whenever live connection/routing is active or a requested live mode falls back.
- **No number invention.** Only configured emergency destinations and stored directory contacts can be
  dialled; the agent never accepts a number from the LLM/caller for routing. Directory changes are
  `operations`/`admin` only, validated as E.164, and audited (`directory_contact_updated`).
- **Token-protected callbacks.** `/twiml/responder`, `/voice/connect-status` and `/twiml/dial-action`
  are protected by HMAC-SHA256 tokens derived from `JWT_SECRET` scoped to `(kind, entity id)` —
  emergency tokens cannot open route endpoints and vice versa. `/twiml/dial-action` and
  `/twiml/connect-action` additionally validate `X-Twilio-Signature` when the Auth Token is configured.
- **Idempotent, terminal-safe state.** `connect_status` / `route.status` move
  `requested → dialing → connected → completed | failed | cancelled`; terminal states are never
  overwritten by late/duplicate Twilio callbacks. Every transition is an immutable `dispatch_events`
  row. If an outbound bridge leg fails, the caller's leg is redirected to a 112 fallback message and a
  ringing outbound leg is cancelled when the caller hangs up.
- **Disclosure rules.** Simulated incidents keep the simulation notice and the `SIMULATED ESCALATION`
  badge. Live incidents are labelled `LIVE CALL TRANSFER` / `LIVE CALLBACK BRIDGE` with the real call
  status; the reply guard blocks "ambulance dispatched" style claims in both modes and the caller is
  never told the responder answered until the status callback says so.
- **SMS honesty.** `send_information_sms` only sends stored/generated knowledge bodies (labelled
  `[ONECALL demo info]` / `[ONECALL AI-generated info]`, truncated to 600 chars) and returns the real
  delivery status; simulated or failed sends are reported as not delivered (the agent reads the
  summary instead). Government checklists (`[ONECALL guide]`, ≤600 chars) and official links
  (`[ONECALL official link]`) follow the same honest delivery reporting.
- **Government guides are curated, not official.** `government_services` rows are plain-language
  summaries with a disclaimer ("not an official government feed … confirm on the official portal");
  no fee amounts are hard-coded (the fee note tells the caller to confirm on the portal), the agent
  is instructed never to invent fees/documents/offices/timelines, and ONECALL never asks for or
  accepts payment, card or bank details on the call. Content is editable in the database.
- **SMS links are bounded and truthful.** Directions/tracking SMS bodies are capped at 600 chars with
  URLs kept intact; directions are only sent after the booking's provider has accepted; before that
  the tool returns `no_provider_assigned` and nothing is sent.
- **Inbound SMS (`/twilio/sms`).** Signed when Auth Token is configured, idempotent by `MessageSid`,
  body length bounded by Twilio (and 4 000 chars stored in the event), media is not downloaded (only
  `media_count`), and the message is linked **only** to the caller's in-progress non-demo call. Real
  inbound texts never attach to synthetic demo calls. The auto-reply TwiML says what happened
  honestly ("part of your call" / "message received") and never claims a human will follow up.
- **Demo Mode safety.** `/api/demo/*` is mounted only when `DEMO_MODE=true` (default for the
  hackathon; set false for production). Demo sessions use fictional `+1 555 01xx` numbers, their own
  orchestrator with `DemoModeSender` (never sends real SMS even when Twilio is configured), and any
  live call handoff requested by the agent is suppressed (no dialling) and reported as
  `suppressed_handoff`. The endpoints are public but rate-limited like the rest of the API and can
  create only synthetic calls/bookings.
- **LLM-generated SMS content.** Generated entries are drafted by the LLM agent through the
  `send_information_sms` tool, validated and bounded by the backend (min 25 / max 600 chars, summary
  derived if missing), stored with `source="llm_agent"`, and always labelled
  `[ONECALL AI-generated info]` in the SMS. The tool is the only path to send; the prompt forbids
  medical/legal/financial/emergency/dangerous content; delivery status is reported honestly and
  never claimed as sent unless the sender returned `sent`.
- **Demo placeholders.** Seeded directory numbers live in the reserved fictional `+1 555 01xx`
  range; seeded recipes are demonstration content. Both are labelled in the UI and API.

## 3. Emergency honesty controls

- Incidents carry `simulated=true` and a `SIMULATION LABEL` of **SIMULATED ESCALATION**.
- Guidance is static, approved, non-diagnostic text stored with the incident; the agent never
  diagnoses and is instructed to direct callers to **112**.
- The dashboard shows a permanent banner: *"Simulated escalation only. ONECALL has not contacted any
  emergency service."*
- No code path contacts emergency agencies.

## 4. Known gaps / production hardening checklist

| Area | Current MVP | Recommended before public launch |
| --- | --- | --- |
| TLS | Provided by the hosting layer / reverse proxy in front of nginx | Enforce HTTPS, HSTS, auto-renewed certificates |
| Ops dashboard auth | Email + password JWT; demo accounts seeded | SSO/MFA for operators, rotate/remove demo accounts (`SEED_DEMO_DATA=false`), shorter token lifetimes + refresh/revocation |
| Token storage | `localStorage` (XSS risk if any injection exists) | HttpOnly, Secure, SameSite cookies with CSRF protection |
| Rate limiting | In-process, per-IP (single worker) | Shared store (Redis) at the edge plus app-level per-account limits |
| Replay protection | Signature validation + offer expiry; Twilio CallSid uniqueness | Twilio request replay window, WAF rules |
| Data at rest | Disk/volume encryption by the cloud provider | PostgreSQL TDE/volume encryption, documented retention & deletion policy (e.g. purge transcripts after N days) |
| PII in prompts | Utterances sent to the LLM provider when enabled | DPA with the LLM provider, redact phone numbers, regional processing |
| Audit immutability | Append-only table, no UPDATE/DELETE endpoints | DB role restrictions / triggers, external log shipping, hash chaining |
| Multi-instance | Single uvicorn worker + in-process EventHub | Redis pub/sub, sticky routing or shared conversation state |
| Dependencies | Pinned versions in `requirements.txt` / lockfile | Automated `pip-audit` / `npm audit` and image scanning in CI |
| Provider verification | Demo seed data labelled `DEMO VERIFIED`; operator can verify/suspend | Real KYC/document checks, fraud detection for provider signups |
| Abuse of voice line | Offer timeout; no per-caller limits yet | Caller-level throttling / blocklist, spend alerts on Twilio |
| Database | Migrations via Alembic; PostGIS enabled in migration | Least-privilege DB user, encrypted backups, restore drills |
| Live connections / call routing | Opt-in modes; default simulated; HMAC-token callbacks; E.164 validation; ops-only directory edits; audited | Only configure destinations you are authorised to call; monitor Twilio call spend; keep `TWILIO_AUTH_TOKEN` set so webhook signatures are validated (API keys alone cannot validate signatures); rotate any secret shared in chat |
| Inbound SMS | Signed webhook (when Auth Token set), idempotent MessageSid, body stored, media not downloaded, rate-limited like other public routes | Carrier/Twilio-level anti-spam, per-number throttle/blocklist, retention policy for message bodies, MMS download only if a product need is proven, confirm `government_services` content with official sources regularly |

## 5. Reporting

This is a hackathon project with fictional demo data. If you find a vulnerability, please open a
private security advisory on the repository rather than a public issue.
