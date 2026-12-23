# ONECALL — Devpost submission draft

> The public repository now exists at <https://github.com/Enendugodwin/onecall>. Replace the
> remaining bracketed placeholders (hosted URL, phone number, demo video) once they exist.
> Everything below reflects what the code actually does.

## Title

**ONECALL — One Number. One Call. Help Comes to You.**

## Elevator pitch (short description)

ONECALL is a real-time voice AI service dispatcher. Call one number, describe what you need in plain
language, approve a provider's quote out loud, and ONECALL sends the job to a local provider — then
confirms only when the provider actually accepts in the portal.

## Inspiration

When something goes wrong — a car breaks down on Lekki-Epe Expressway, a socket starts sparking, a
pipe bursts — the hard part is not finding a phone number. It is knowing who is available, what they
charge, whether they will actually come, and coordinating all of it while you are standing beside a
broken car. Existing options are either search results or IVR menus that read numbers. We wanted one
number that behaves like a competent dispatcher: understand the need, check you are safe, find
nearby verified providers, get your explicit approval, follow through until a provider accepts, and
tell the truth about the status at every step.

## What it does

- **Roadside assistance (complete):** safety check → location capture → ranked provider discovery →
  quote with estimated arrival → explicit caller approval → offer sent to the first provider →
  provider accepts/declines in the portal → timeout/fallback to the next provider → SMS + tracking
  link → job status through completion.
- **Home services (complete):** the same lifecycle for electricians, plumbers and appliance
  technicians.
- **Emergency assistance (safe, simulated):** deterministic detection of medical, fire, accident,
  safety and rescue emergencies before any LLM call; concise non-diagnostic guidance to dial **112**;
  a high-priority incident in the operations dashboard with acknowledge/close controls; and an
  explicit, always-present statement that the escalation is **simulated** and no emergency service was
  contacted.
- **One number, multiple needs:** a single call can carry more than one request (e.g. an electrician
  plus a clinic enquiry) without an IVR menu.
- **Three connected interfaces:** the caller (phone + tracking page), the provider portal
  (availability, incoming offers with a live countdown, accept/decline with ETA, job status updates)
  and the operations dashboard (live calls, bookings, offers, timeline, incidents, providers, audit
  trail, WebSocket live updates).

## How we built it

- **Twilio Voice:** Twilio Programmable Voice with **Conversation Relay**. Our FastAPI endpoint
  `/twiml` returns `<Connect><ConversationRelay url="wss://…/ws/relay">`. The WebSocket handler
  processes `setup`, accumulates partial `prompt`s, handles `interrupt` and `dtmf`, and streams
  sentence-level `text` tokens back. Twilio webhook and WebSocket signatures are validated with
  `RequestValidator`. When a live connection is configured, the relay ends with a `handoffData`
  message and Twilio's `<Connect action>` returns either `<Dial><Number>…` to reroute the caller's
  call or a conference bridge while ONECALL calls the destination on the caller's behalf.
- **Beyond bookings:** a verified **contact directory** lets callers say "I need to talk to GTBank
  customer support" and be transferred/bridged to that line (or hear the stored number when routing
  is simulated); an **SMS information library** texts recipes and ingredients ("I want to cook a
  meal" → "Jollof rice") with honest delivered/simulated/failed reporting. Stored recipes are served
  first; for anything else the **LLM agent generates the SMS itself** (ingredients, short steps and
  a spoken summary), the backend validates it, saves it to the library and labels it AI-generated so
  later calls reuse it. Live emergency connection (`transfer` or outbound `bridge`) is opt-in with
  hard safety defaults; the demo stays simulated.
- **Always-on personal assistant on the same number:** **government service guides** for Nigerian
  services — driver's licence (new/renewal, FRSC), passport (new/renewal, NIS), NIN (NIMC), TIN
  (FIRS), business name/company registration (CAC) — read aloud from curated guides and texted as a
  checklist (`[ONECALL guide] … Official portal: … Confirm details on the official portal.`) or an
  official link; **SMS directions** (Google Maps link + pin) after the provider accepts and a
  **tracking link** on request; **callers can text long details during the call** to the ONECALL
  number (inbound SMS webhook links the text to the active call, the agent reads it with
  `get_caller_messages` or sees it in conversation history and uses it, e.g. a full address); and
  **memory** — the caller's last service location is reused ("Use my last location.") and "Any
  update on my booking?" works from a later call. Fees are never invented; ONECALL never takes
  payment and only points to official portals.
- **Demo Mode (`/demo`):** judges can try everything without a phone: one-click guided scenarios and
  an interactive in-browser call simulator that drive the real orchestrator, tools and database, with
  a live backend-state panel and "act as the provider" accept/decline buttons — using synthetic
  `+1 555 01xx` calls that never send real SMS or dial out.
- **AI orchestration:** a central orchestrator runs deterministic emergency rules first, then either a
  hosted OpenAI-compatible model with function calling (30 typed backend tools) or a clearly labelled
  deterministic telephone-dialogue adapter when no API key is configured. A post-generation guard
  blocks any claim that a provider accepted unless the database recorded it, and enforces the
  emergency simulation disclosure. LLM errors fall back to the adapter.
- **Deterministic dispatch engine:** the LLM can only request tools. Backend code enforces caller
  approval (provider + amount must match), the booking state machine
  (`DRAFT → PENDING_CALLER_APPROVAL → APPROVED → OFFERED_TO_PROVIDER → PROVIDER_ACCEPTED → …`)
  with an immutable `dispatch_events` log, provider-timeout expiry/fallback driven by a background
  sweeper, and idempotency.
- **Provider discovery:** verified + active + available + in-radius providers, ranked by distance,
  rating and reliability. PostgreSQL + PostGIS (`ST_DistanceSphere`) in production; haversine in
  SQLite dev/tests.
- **Stack:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic; PostgreSQL + PostGIS; Next.js 16,
  React 19, TypeScript, Tailwind CSS 4; Twilio SMS; Docker Compose + Nginx.
- **Testing:** 184 backend tests covering rules, provider search, state machine, dispatch/fallback,
  scripted dialogue, emergency workflows, live emergency transfer/bridge and directory routing
  handoffs, SMS recipe delivery honesty, LLM-generated SMS content, government guides, SMS
  directions/tracking links, inbound SMS during a call, assistant memory, Demo Mode safety, LLM tool
  calling with a fake client (including a misbehaving model that tries to skip approval), truth
  guard, signatures, RBAC/IDOR, notifications, the Conversation Relay WebSocket protocol, REST APIs,
  and a full end-to-end roadside booking.

## Challenges we ran into

- **Making "accepted" mean accepted.** LLMs love to say a provider "has accepted" or "is on the way".
  We moved every lifecycle fact into the database and added a deterministic reply guard so the agent
  can only confirm what the provider portal actually recorded.
- **Emergency safety without a real integration.** We did not want to fake an emergency dispatch. The
  emergency workflow runs before the LLM, never searches for commercial providers, gives approved 112
  guidance, and labels the operator escalation as simulated everywhere.
- **Reliability without credentials.** We built a labelled deterministic adapter that drives the same
  tools and workflows, so the entire lifecycle is demonstrable and testable offline; the hosted LLM is
  an enhancement with graceful fallback.
- **Real-time state in a small deployment.** Live dashboards use a WebSocket hub plus polling
  fallback, and the Conversation Relay handler runs each turn in a worker thread so the socket stays
  responsive.
- **Location surprises.** Lagos locations are often landmarks rather than addresses, so we used a
  deterministic gazetteer with correction handling before approval.

## Accomplishments we are proud of

- The complete lifecycle works from a real-time WebSocket call through provider acceptance in the
  portal, SMS/SMS-simulation, tracking page and dashboard, with every step auditable — and the same
  call can answer a passport question, text the checklist, send directions after acceptance, or
  read an address the caller texted mid-call.
- Provider decline or timeout produces an honest fallback to the next provider — and never a false
  confirmation.
- The UI is a cohesive, responsive product across landing, `/demo` simulator, tracking, provider
  portal and a Twilio-Console-style light operations dashboard, not a generic template.
- 184 automated tests, including a misbehaving-LLM test proving approval cannot be bypassed.

## What we learned

- Voice agents need deterministic guard rails around them; the prompt is not a security boundary.
- Explicit approval plus idempotency in the backend makes a tool-calling agent dramatically safer.
- Labelling demo data and simulated escalation builds more confidence than hiding it.

## What's next

- Verify and tune the live Twilio phone line (voice, latency, barge-in, accents) and add WhatsApp
  notifications where supported.
- Replace the gazetteer with a real geocoder and PostGIS address search; add real provider
  onboarding/KYC.
- Add the remaining categories (healthcare, legal, utilities, education, delivery, financial) on the
  same orchestrator and dispatch engine.
- Production hardening from `docs/security.md`: SSO/MFA for operators, HttpOnly session cookies,
  shared rate limiting, retention policy, and an authorised emergency integration with the appropriate
  agencies/telecom partners — never a simulated one presented as real.

## Built with

`twilio` · `conversation-relay` · `fastapi` · `python` · `openai` · `pydantic` · `sqlalchemy` ·
`postgresql` · `postgis` · `alembic` · `next.js` · `react` · `typescript` · `tailwindcss` ·
`websockets` · `docker` · `nginx`

## Links (fill in before submitting)

- Public repository: <https://github.com/Enendugodwin/onecall> (MIT)
- Hosted app: `<https://onecall.example.com>` (operations dashboard `/ops`, provider portal `/provider`)
- Judges' phone number: `<+1…>`
- Demo video (YouTube, < 3 min): `<https://youtu.be/…>`

## Try it out — demo credentials

| Role | Email | Password |
| --- | --- | --- |
| Operations | `ops@onecall.demo` | `OneCall-Demo-2027!` (or the deployed `DEMO_PASSWORD`) |
| Admin | `admin@onecall.demo` | same |
| Provider (Lekki Motorcare) | `lekki.motorcare@onecall.demo` | same |
| Provider (Ajah Express Mechanics) | `ajah.mechanics@onecall.demo` | same |

Call the ONECALL number, describe a breakdown around **Lekki-Epe Expressway**, confirm you are safe,
approve the quote, then accept the offer in the provider portal at `/provider` and watch the booking
in `/ops`. Try *"My father is having difficulty breathing"* to see the simulated emergency workflow.
