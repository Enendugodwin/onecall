# ONECALL — Security & Trust

This document describes the threat model, the controls implemented in the codebase, and what must be
done before a real public deployment. ONECALL handles caller phone numbers, approximate locations and
service requests, so the bar is "minimise, protect, audit".

## 1. Trust boundaries

| Boundary | Assets | Threats |
| --- | --- | --- |
| Internet → Twilio webhooks (`/twiml`, `/twiml/connect-action`, `/voice/status`, `/ws/relay`) | Call routing, transcripts, incident creation | Forged requests, spam calls, resource exhaustion |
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
  `/twiml`, `/twiml/connect-action` and `/voice/status`; invalid or missing signatures → `403`.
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

## 5. Reporting

This is a hackathon project with fictional demo data. If you find a vulnerability, please open a
private security advisory on the repository rather than a public issue.
