# ONECALL — Architecture

> One Number. One Call. Help Comes to You.

ONECALL is a modular monolith: a FastAPI backend (voice, agent orchestration, deterministic
dispatch engine, bookings, providers, emergency, notifications, audit) and a Next.js frontend
(caller landing/tracking, provider portal, operations dashboard). Everything runs from one
`docker compose up` on a small VPS.

## 1. System context

```mermaid
flowchart LR
    Caller["Caller (phone)"] -->|PSTN call| Twilio["Twilio Voice<br/>Conversation Relay"]
    Twilio -->|"WSS /ws/relay<br/>setup · prompt · interrupt · dtmf"| Backend["ONECALL backend<br/>(FastAPI, single process)"]
    Twilio -->|"POST /twiml<br/>signed webhook"| Backend
    Backend -->|"text tokens"| Twilio
    Twilio -->|"TTS audio"| Caller

    subgraph BackendApp["FastAPI modular monolith"]
        Voice["voice/<br/>TwiML + signatures"]
        Relay["api/relay.py<br/>Conversation Relay WS"]
        Orch["agent/orchestrator.py<br/>emergency rules → dialogue → truth guard"]
        LLM["agent/llm_agent.py<br/>OpenAI-compatible tool calling"]
        Scripted["agent/scripted.py<br/>labelled local adapter"]
        Tools["agent/tools.py<br/>30 validated tools"]
        Dispatch["services/dispatch.py<br/>state machine · offers · fallback"]
        Providers["services/providers.py<br/>PostGIS / haversine search"]
        Emergency["services/emergency.py + emergency_connect.py<br/>incidents · simulated / live connect"]
        Routing["services/call_routing.py<br/>contact directory · call transfer / bridge"]
        Know["services/knowledge.py<br/>SMS information library"]
        Govt["services/government.py<br/>curated government guides"]
        InSms["services/inbound_sms.py<br/>caller texts during a call"]
        Notify["services/notifications.py<br/>Twilio SMS / simulated"]
        Hub["events.py<br/>in-process EventHub"]
    end

    Voice --> Relay
    Relay --> Orch
    Orch --> LLM
    Orch --> Scripted
    LLM --> Tools
    Scripted --> Tools
    Tools --> Dispatch
    Tools --> Providers
    Tools --> Emergency
    Tools --> Routing
    Tools --> Know
    Tools --> Govt
    Tools --> InSms
    Dispatch --> Notify
    Tools --> Notify

    DB[("PostgreSQL + PostGIS<br/>(SQLite in dev/tests)")] --- BackendApp
    TW["Twilio Messaging<br/>POST /twilio/sms"] --> InSms
    Backend -->|REST /api/*| Frontend["Next.js frontend<br/>/ · /demo · /track/[id] · /provider · /ops"]
    Hub -->|"WS /ws/events"| Frontend
    ProviderUser["Provider (browser)"] --> Frontend
    OpsUser["Operations (browser)"] --> Frontend
    Notify -.->|"SMS confirmation + tracking link"| Caller
```

## 2. Repository layout

```
onecall/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI factory, middleware (CORS, rate limit, security headers), lifespan
│   │   ├── config.py          pydantic-settings configuration (env vars / .env)
│   │   ├── context.py         AppContext: engine, session factory, hub, sender, orchestrator
│   │   ├── database.py        engine/session helpers (SQLite + PostgreSQL)
│   │   ├── models.py          SQLAlchemy ORM models (20 tables)
│   │   ├── enums.py           statuses, labels, service categories, simulation notice
│   │   ├── security.py        scrypt password hashing, JWT create/decode
│   │   ├── events.py          EventHub pub/sub for WebSocket live updates
│   │   ├── sweeper.py         background offer-expiry / fallback loop
│   │   ├── seed.py            clearly-labelled Lagos demo data
│   │   ├── agent/
│   │   │   ├── rules.py       deterministic emergency detection, intent classification, yes/no
│   │   │   ├── tools.py       typed tool registry (30 tools) + ToolContext
│   │   │   ├── llm_agent.py   hosted-LLM tool-calling loop (OpenAI-compatible)
│   │   │   ├── scripted.py    deterministic telephone dialogue adapter (no key required)
│   │   │   └── orchestrator.py emergency-first orchestration + reply truth guard
│   │   ├── services/
│   │   │   ├── providers.py   PostGIS/haversine discovery, eligibility, ranking, quotes
│   │   │   ├── dispatch.py    booking state machine, offers, fallback, tracking, serialisation
│   │   │   ├── emergency.py   incidents, simulated escalation, acknowledge/close
│   │   │   ├── emergency_connect.py  live emergency connection state (requested→dialing→connected→…)
│   │   │   ├── call_routing.py       contact directory lookup + routed-call state machine
│   │   │   ├── knowledge.py   SMS information library (stored demo entries + LLM-generated entries)
│   │   │   ├── government.py  curated government service guides + checklist/official-link SMS
│   │   │   ├── inbound_sms.py inbound SMS storage, active-call linking, caller_sms events
│   │   │   ├── demo.py        Demo Mode: guided scenarios + interactive call simulator
│   │   │   ├── location.py    Lagos gazetteer geocoding
│   │   │   ├── notifications.py  Twilio SMS (Auth Token or API key) / simulated sender, templates
│   │   │   └── audit.py       append-only audit events
│   │   ├── voice/
│   │   │   ├── twiml.py       <Connect><ConversationRelay> TwiML builders
│   │   │   ├── signatures.py  X-Twilio-Signature validation (HTTP + WebSocket)
│   │   │   ├── handoff_flow.py  execute transfers / outbound bridges, responder TwiML, status callbacks
│   │   │   ├── emergency_twiml.py  Dial / Conference / Say TwiML builders
│   │   │   └── emergency_connector.py  Twilio REST telephony client (calls.create / calls.update)
│   │   ├── twilio_rest.py     Twilio REST client factory (API Key or Auth Token)
│   │   └── api/               auth, provider, ops, caller, voice, relay, sms, government, health routers
│   ├── alembic/               migrations (initial schema + live connections/routing/knowledge + personal assistant)
│   ├── tests/                 184 pytest tests (unit, integration, API, WebSocket, E2E)
│   ├── Dockerfile
│   ├── requirements.txt / requirements-dev.txt
│   └── pytest.ini
├── frontend/
│   └── src/
│       ├── app/               / (landing), /demo (Demo Mode console), /track/[id], /provider, /ops
│       ├── components/        CallerTracking, DemoConsole, ProviderPortal, OpsDashboard, shared UI
│       └── lib/               typed API client, hooks (polling, live WS, session), formatting
├── infrastructure/nginx/onecall.conf
├── docs/                      architecture, security, deployment, demo-script, testing, dev-log
├── docker-compose.yml         db (postgis) + backend + frontend + nginx
├── .env.example
├── LICENSE                    MIT
└── README.md
```

## 3. Technology stack

| Layer | Technology |
| --- | --- |
| Voice platform | Twilio Programmable Voice + **Conversation Relay** (real-time STT/TTS + WebSocket) |
| Backend | Python 3.12, FastAPI 0.168, Pydantic 2, SQLAlchemy 2.1, Alembic |
| AI | OpenAI-compatible chat-completions with function calling (`openai` SDK); deterministic rules + guard; labelled scripted adapter when no key is configured |
| Database | PostgreSQL 16 + PostGIS (`ST_DistanceSphere` radius filtering); SQLite for development/tests |
| Frontend | Next.js 16 (App Router, standalone output), React 19, TypeScript, Tailwind CSS 4 |
| Realtime | WebSockets: Conversation Relay (`/ws/relay`) and dashboard events (`/ws/events`) |
| Notifications | Twilio SMS when credentials are configured, otherwise a recorded *simulated* sender |
| Infra | Docker Compose, Nginx reverse proxy, health checks, single uvicorn worker |

## 4. Data model

SQLAlchemy models in `app/models.py`; UUID string primary keys; naive-UTC timestamps (serialised
with `Z`). Alembic migration `alembic/versions/*_initial_onecall_schema.py`.

| Table | Purpose |
| --- | --- |
| `users` | Portal logins: `admin`, `operations`, `provider` (linked to `providers.id`) roles |
| `callers` | Caller identity keyed by phone number + personal-assistant memory (`saved_location_text`, `saved_lat`, `saved_lon`, `saved_location_updated_at`) |
| `providers` | Business name, category, location (lat/lon), radius, verification status/label, account status, availability, rating, completed jobs, `is_demo` |
| `provider_services` | Service type, stored price (minor units / kobo), currency, quote method, default ETA |
| `service_requests` | Caller's request + recorded approval (`approval_status`, approved provider/amount/eta) |
| `quotes` | Quote snapshot for the approved provider |
| `bookings` | Booking lifecycle state, reference (`OC-XXXXXX`), quote/ETA, provider, idempotency key |
| `provider_offers` | Each offer sent to a provider (sequence, status, expiry, response) — unique per booking+provider |
| `dispatch_events` | **Immutable** append-only log of every request/booking/offer/escalation event |
| `emergency_incidents` | Kind, description, location, guidance, `simulated`, escalation status, operator ack/close |
| `notifications` | Every SMS attempt with status (`sent` / `failed` / `simulated`) and provider message id |
| `calls` | Twilio call session (`twilio_call_sid`, from/to, status, timestamps) |
| `conversations` | JSON conversation state per call (flow, location, candidates, booking id, ...) |
| `conversation_events` | Transcript + tool calls + system events per conversation (incl. `caller_sms` for texts sent during a call) |
| `directory_contacts` | Business/support contacts for call routing (alias-scored lookup; demo entries flagged) |
| `call_routes` | Directory call-routing attempts with mode (`transfer` / `bridge`), status and handoff data |
| `knowledge_sources` | SMS information library: `seed` recipes + LLM-generated entries (`source="llm_agent"`), keyword scoring, spoken summary, SMS body |
| `government_services` | Curated government service guides (driver's licence, passport, NIN, TIN, CAC): agency, aliases, documents, steps, fee/processing notes, official URL/phone, source note, active flag |
| `sms_messages` | Inbound SMS from callers (`from_number`, `to_number`, `body`, `provider_message_sid`, `media_count`) linked to the caller's active non-demo call/conversation |
| `audit_events` | Security-relevant audit trail (logins, availability, accept/decline, cancellations, verification) |

`provider_service_areas` and `provider_availability` from the planning notes are folded into
`providers` (lat/lon + `service_radius_km`, `availability` + `available_since`) for the MVP.

## 5. Booking lifecycle (deterministic state machine)

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> PENDING_CALLER_APPROVAL
    PENDING_CALLER_APPROVAL --> APPROVED: caller approved quote
    PENDING_CALLER_APPROVAL --> REJECTED: caller declined
    APPROVED --> OFFERED_TO_PROVIDER: offer sent
    OFFERED_TO_PROVIDER --> PROVIDER_ACCEPTED: provider accepts (portal)
    OFFERED_TO_PROVIDER --> OFFERED_TO_PROVIDER: provider declines / offer expires → next provider
    OFFERED_TO_PROVIDER --> EXPIRED: no suitable provider left
    PROVIDER_ACCEPTED --> PROVIDER_EN_ROUTE
    PROVIDER_EN_ROUTE --> PROVIDER_ARRIVED
    PROVIDER_ARRIVED --> IN_PROGRESS
    IN_PROGRESS --> COMPLETED
    DRAFT --> CANCELLED
    PENDING_CALLER_APPROVAL --> CANCELLED
    APPROVED --> CANCELLED
    OFFERED_TO_PROVIDER --> CANCELLED
    PROVIDER_ACCEPTED --> CANCELLED
    PROVIDER_EN_ROUTE --> CANCELLED
    PROVIDER_ARRIVED --> CANCELLED
    IN_PROGRESS --> CANCELLED
```

`ALLOWED_TRANSITIONS` in `app/services/dispatch.py` rejects every other transition with
`invalid_transition`. Each transition writes a `dispatch_events` row and publishes a live event.

### Enforced rules

- **Caller approval is a database fact.** `send_provider_offer` refuses unless
  `service_requests.approval_status == "approved"` **and** the approved provider and amount match the
  offer (`caller_approval_required` / `approval_mismatch`). The LLM cannot skip this.
- **Offer ≠ acceptance.** A booking stays `OFFERED_TO_PROVIDER` until the provider portal calls
  `accept_offer`, which writes `provider_accepted`, sets `accepted_at`, and only then sends the caller
  the confirmation SMS.
- **Idempotency.** One booking per service request; offers are unique per (booking, provider);
  `send_provider_offer` and `create_service_request` accept idempotency keys.
- **Timeout & fallback.** `expire_overdue_offers` (run by the sweeper every `SWEEPER_INTERVAL_SECONDS`)
  expires overdue offers and offers the job to the next-ranked eligible provider. Declines trigger the
  same fallback immediately. When no providers remain the booking becomes `EXPIRED`, the service
  request is marked `escalated`, the caller is notified and an operator escalation event is recorded.

### Provider discovery & ranking (`app/services/providers.py`)

Candidates must be: offering the service type, `verification_status == verified`,
`account_status == active`, `availability == true`, and within `service_radius_km` of the caller.

- **PostgreSQL:** distance and radius filtering use PostGIS
  (`ST_DistanceSphere(ST_SetSRID(ST_MakePoint(lon, lat), 4326), ...)`); the migration enables
  `postgis`.
- **SQLite (dev/tests):** the same selection is computed in Python with the haversine formula.

Score (lower is better):

```
score = distance_km + (5 - rating) * 3 - min(completed_jobs, 100) / 100
```

Ties break by distance, then name. Excluded providers: offline, pending verification, suspended.

## 6. AI orchestration

```
caller text ──► record conversation event
                    │
              deterministic emergency rules (regex, no LLM)
                    │ emergency?  ──► emergency workflow immediately (guidance + incident + escalation)
                    ▼ no
   effective mode = scripted  ──► ScriptedAgent (rules-driven dialogue, same tools)
   effective mode = openai    ──► LLMAgent tool-calling loop (max 6 iterations, 8 s timeout)
                    │ exception / timeout / empty → fall back to ScriptedAgent for this turn
                    ▼
              truth & safety guard (guard_reply)
                    │  • blocks "provider accepted / on the way" unless DB status ≥ PROVIDER_ACCEPTED
                    │  • forces the simulation disclosure on emergency replies
                    ▼
              record agent event + send text tokens over WebSocket
```

- **`LLM_MODE=auto`** uses the hosted LLM when `OPENAI_API_KEY` is set, otherwise the **labelled
  local scripted adapter**. `LLM_MODE=scripted` forces the local adapter; `openai` requires the key.
- The system prompt (`agent/llm_agent.py`) states the workflow and hard rules (prices from tools only,
  approval before offers, never claim acceptance before the DB confirms it, demo-provider labels,
  emergency honesty, call `112`).
- Every LLM tool call is validated with Pydantic and executed by the deterministic backend. Tool
  results are appended as `tool` messages; the loop ends when the model returns plain content.
- **`guard_reply`** (deterministic, post-generation) protects against prompt drift or a misbehaving
  model: acceptance claims without a matching database event are replaced with an honest "still
  waiting" reply; emergency replies mentioning emergency services must carry the simulated-escalation
  notice.

### Tool catalogue (`app/agent/tools.py`)

| Tool | Responsibility |
| --- | --- |
| `classify_request` | Service + info intent classification |
| `detect_emergency` | Emergency detection + approved guidance |
| `capture_location` / `confirm_location` | Geocode caller words against the Lagos gazetteer; confirm/correct |
| `search_providers` | Verified, active, available, in-radius providers ranked |
| `check_provider_availability` | Availability / verification check for one provider |
| `retrieve_provider_details` | Public provider details |
| `get_service_quote` | Stored price, ETA estimate, quote method (never invented) |
| `create_service_request` | Create/update the pending request (idempotent) |
| `record_caller_approval` | Record explicit caller approval/decline of a named provider + amount |
| `send_provider_offer` | Create booking (approval required) and send offer; does **not** mean accepted |
| `accept_service_request` / `decline_service_request` | Provider-authenticated only (portal actions) |
| `track_service_request` | Truthful current status from the database |
| `cancel_service_request` | Cancel an open booking (cancels open offers, notifies caller) |
| `notify_caller` | Send SMS via Twilio or the recorded simulated sender |
| `create_emergency_incident` / `update_emergency_location` | High-priority incident (live or simulated depending on configuration) |
| `connect_emergency_services` | Live emergency connection: request a handoff to reroute the caller (`transfer`) or call the emergency destination on the caller's behalf (`bridge`). In simulated mode reports `requested=false` and places no call. |
| `search_directory` | Find a business / customer-support line in the contact directory (e.g. "GTBank customer support") |
| `route_call_to_contact` | Transfer or bridge the caller to a directory contact when call routing is live; simulated mode reads the stored number instead |
| `send_information_sms` | Look up a stored library entry; if none matches, the LLM agent supplies generated `title`/`sms_body`/`summary`, which the backend validates, stores (`source="llm_agent"`) and SMSes. Returns truthful delivery status (`sent` / `simulated` / `failed`). |
| `search_government_services` | Alias-scored lookup across the curated government guides from the caller's words ("I need a drivers license", "renew my passport", "register a business name"). Returns guides with disclaimer; never invents fees/documents. |
| `get_government_service` | Load one full guide (documents, steps, fee note, processing note, official URL) and set it as the guide in context (`gov_service_id`). |
| `send_government_checklist_sms` | Text the selected guide: documents, first steps and official portal URL, `<600` chars, labelled `[ONECALL guide] … Confirm details on the official portal.` Returns truthful delivery. |
| `send_official_link_sms` | Text just `[ONECALL official link] <service> (<agency>) — <url>. Curated guide only; confirm details on the official portal.` |
| `send_directions_sms` | Once the booking's provider has accepted, text the provider name/address plus a Google Maps **directions** link (from the booking/caller-saved origin) and a map pin. Before acceptance raises `no_provider_assigned` and sends nothing. |
| `send_tracking_link_sms` | Text the booking's `/track/{booking_id}` tracking URL. |
| `get_caller_messages` | Recent inbound SMS from the caller's number (body, received_at, `linked_to_this_call`, media_count) so the agent can read a long address/detail texted mid-call. |
| `escalate_to_human` | Queue a human escalation event for the operations dashboard |

## 7. Voice integration (Twilio Conversation Relay)

**Chosen integration:** `<Connect><ConversationRelay>` (accepted by the hackathon rules alongside
Agent Connect, Media Streams and Elastic SIP Trunking). Twilio Agent Connect was evaluated as well:
its Python SDK (`twilio-agent-connect`) is middleware on top of Conversation Relay plus Twilio
Conversation Orchestrator and Memory services, which require extra provisioned resources
(`TWILIO_CONVERSATION_CONFIGURATION_ID`, memory store) and a service-setup wizard. Direct
Conversation Relay needs only the phone number, the AI addendum acceptance and a public HTTPS/WSS
URL, gives full control over latency and state, and leaves the door open to wrapping the same
`Orchestrator.handle_turn` with TAC later.

### Call flow

1. Caller dials the Twilio number. Twilio `POST`s to `/twiml` (signature validated).
2. `/twiml` returns:
   ```xml
   <Response><Connect action="https://<host>/twiml/connect-action">
     <ConversationRelay url="wss://<host>/ws/relay" welcomeGreeting="..." language="en-US"
        ttsProvider="Google" voice="en-US-Chirp3-HD-Aoede" transcriptionProvider="Deepgram"
        interruptible="speech" hints="...">
       <Parameter name="callerNumber" value="+234..."/>
     </ConversationRelay>
   </Connect></Response>
   ```
3. Twilio opens `wss://<host>/ws/relay` (signature in `X-Twilio-Signature`, validated when
   `TWILIO_VALIDATE_SIGNATURES=true` and an auth token is configured).
4. `setup` → upsert `callers`, `calls`, `conversations` (by `callSid`; a reconnect reuses the
   existing conversation).
5. `prompt` messages are accumulated while `last=false`; on `last=true` the utterance runs in a
   worker thread (`asyncio.to_thread`) so the event loop stays responsive. The reply is split into
   sentences and sent as `text` tokens with `interruptible/preemptible` and `last=true` on the final
   token.
6. `interrupt` cancels the in-flight reply task and records `caller_interrupted`.
7. `dtmf` digits `1`/`2` map to "yes"/"no" (handy for approval).
8. `error` messages are logged. Unknown/malformed JSON is ignored.
9. Disconnect marks the call `completed`, records an audit event and emits `call.ended`.

### Emergency workflow (`app/services/emergency.py`)

- Deterministic regex rules detect medical, fire, accident, safety and rescue emergencies before any
  LLM call and never wait for provider search, payment or ranking.
- The caller hears the official number (`112`), concise non-diagnostic guidance, and the explicit
  notice: *"This is a simulated escalation for the demo; ONECALL has not contacted any emergency
  service."*
- A high-priority `emergency_incidents` row is created (`simulated=true`, guidance stored), a human
  escalation event is queued, and the incident appears live in the operations dashboard where an
  operator can acknowledge and close it.
- No fake emergency calling is implemented. Real integration would require agency/telecom agreements.
- Live modes are opt-in (`EMERGENCY_CONNECT_MODE=transfer|bridge` + `EMERGENCY_DESTINATION_NUMBERS`
  + Twilio REST credentials + `TWILIO_PHONE_NUMBER`); otherwise the workflow stays simulated.

### Live emergency connection (`transfer` / outbound `bridge`)

When live mode is configured, the incident is created with `simulated=false` and `connect_mode` set.
After the caller's location is known (or immediately if the first utterance includes it, or on the
next caller turn otherwise) the scripted emergency workflow calls `connect_emergency_services`:

1. `emergency_connect.request_connect` sets `connect_status=requested` and the tool stores
   `pending_handoff = {"kind":"emergency","incident_id","mode"}` in conversation state.
2. The relay sends the spoken reply, then sends the Conversation Relay
   `{"type":"end","handoffData":"…"}` message. Twilio returns control to
   `POST /twiml/connect-action`, which parses `HandoffData` (`handoff_flow.execute_handoff`).
3. **transfer** → incident `dialing`, responds `<Dial action=…><Number>dest1</Number>…</Dial>`
   (TwiML `callerId` = ONECALL number, tries destinations in order, 25 s timeout). No REST call is
   needed to reroute the caller's leg.
4. **bridge** → ONECALL calls `calls.create(to=dest, from_=TWILIO_PHONE_NUMBER,
   url=/twiml/responder?kind=emergency&id=…&token=…, status_callback=/voice/connect-status?…)`, stores
   the outbound SID, and holds the caller in a conference room `onecall_<incident>` (`<Dial><Conference
   startConferenceOnEnter endConferenceOnExit>`). The responder hears a short context announcement
   (caller description + location) and joins the same room.
5. `/twiml/dial-action` (caller leg end) and `/voice/connect-status` (outbound leg) update the incident
   to `connected` / `completed` / `failed` / `cancelled`. On failure the caller is redirected to a
   message telling them to call 112 directly, and a ringing outbound leg is cancelled when the caller
   hangs up. `GET /api/ops/incidents` exposes `connect_mode`, `connect_status`, `connect_status_label`,
   `connect_destination_masked`, `connected_at`; the ops dashboard shows live-connection chips and the
   detail line. Every transition writes a `dispatch_events` row.

### Directory call routing & SMS knowledge

- **Contact directory** (`directory_contacts`): alias-scored lookup (`search_directory`). Seeded
  entries are explicitly demo entries with fictional `+1 555 01xx` numbers; operators can update
  numbers/active state through `PATCH /api/ops/directory/{id}`.
- **Call routing** (`call_routes`): `route_call_to_contact` reuses the same handoff plumbing with
  `handoffData = {"kind":"route","route_id","mode"}` and `CALL_ROUTING_MODE=transfer|bridge`. In
  `simulated` mode (default) no route is created and the agent honestly reads the stored number.
- **Knowledge library** (`knowledge_sources`): entries have a `source`:
  - `seed` — six bundled demo recipes with keyword scoring, a voice-friendly ingredient `summary`
    and an SMS body labelled `[ONECALL demo info]`. Used by the scripted adapter (no LLM) and as the
    first match for any caller.
  - `llm_agent` — **generated by the LLM agent on demand**. When the caller asks for something not in
    the library (e.g. "how do I cook pasta?"), the agent drafts `title`, `sms_body` (ingredients +
    short steps, ≤ ~500 chars) and `summary` and calls `send_information_sms` again. The backend
    validates (min 25 chars, truncated to 600, no empty summary), stores the entry under a unique
    slug with derived keywords, and labels the SMS `[ONECALL AI-generated info]`. Future requests
    (including from scripted mode) are served from the stored entry. The prompt forbids generating
    medical, legal, financial, emergency, dangerous or illegal advice.
- `send_information_sms` sends via the configured SMS sender and returns the true `delivery` status;
  the agent reports it honestly (simulated/failed → reads the summary rather than claiming a text
  arrived). Demo Mode sessions use the demo sender, so they never actually send.

### Personal assistant: government guides, SMS links and texts during a call

- **Government service guides** (`services/government.py`, `government_services` table): seven
  curated guides for Nigerian government services — new/renewal driver's licence (FRSC), new/renewal
  passport (NIS), NIN (NIMC), TIN (FIRS/state), business name/company registration (CAC). Each guide
  stores an agency, summary, documents checklist, steps, fee note (no hard-coded amounts — "confirm
  on the official portal"), processing note, official URL and source note ("not an official
  government feed"). Aliases are scored with word boundaries so "renew my passport" picks the
  renewal guide and "I need a driver's licence" picks the new-licence guide. The agent calls
  `search_government_services` → `get_government_service` → `send_government_checklist_sms` or
  `send_official_link_sms`; every reply/SMS points to the official portal; no payment details are
  requested. Public read-only API: `GET /api/government/services[/{id}]`.
- **SMS directions and links** (`send_directions_sms`, `send_tracking_link_sms`): directions use
  Google Maps URLs (`/maps/dir/?api=1&origin=…&destination=…` + `/maps/search/?api=1&query=…`) built
  from the booking's location (falling back to the caller's saved location) and the provider's
  coordinates; the SMS is bounded to 600 chars without truncating the URLs. Directions require the
  provider to have accepted (`PROVIDER_ACCEPTED` or later); otherwise the tool returns
  `no_provider_assigned` and the agent says so honestly. The tracking link comes from
  `notifications.tracking_url(settings.web_base_url, booking_id)`.
- **Inbound SMS during a call** (`services/inbound_sms.py`, `POST /twilio/sms`): Twilio Messaging
  webhook, signature-validated like the voice webhooks. Stores `sms_messages` (idempotent on
  `MessageSid`), creates the caller if new, links the SMS to the caller's most recent in-progress
  **non-demo** call/conversation, and appends a `conversation_events` row with `role="caller_sms"`.
  The LLM history maps `caller_sms` to a user message `[SMS the caller just sent to ONECALL] …`, and
  `get_caller_messages` gives on-demand access for the scripted adapter and the LLM. The webhook
  replies with TwiML `<Message>` confirming receipt ("…it's now part of your call. Tell the
  assistant you've sent it."). SMS text is treated as untrusted data (prompt rule 16/17). Demo Mode
  calls are never linked by the real webhook; guided scenarios use `allow_demo=True` internally and
  the demo API has `POST /api/demo/sessions/{id}/text`.
- **Personal-assistant memory**: `search_providers` saves the caller's last service location
  (`callers.saved_location_*`); the scripted adapter reuses it for "same place" / "last location" /
  "last time" phrases. The LLM sees the state and tool results and can capture the saved location
  when asked. `_resolve_booking` falls back to the caller's most recent booking so "Any update on my
  booking?" works on a later call.

### Demo Mode (`/demo`, `/api/demo/*`, `DEMO_MODE=true`)

- **Synthetic calls**: `services/demo.py` creates a `Caller` with a fictional `+1 555 01xx` number, a
  `Call` with `direction="demo"`, `to_number="demo-mode"`, `twilio_call_sid="CA-demo-…"`, and a
  `Conversation` whose state carries `demo_mode: true`. Calls still appear in `/ops` (marked *Demo
  Mode* in the live-calls list) and every action writes the same `dispatch_events` / `audit_events`.
- **Guided scenarios**: 12 declarative scenarios (steps: `say`, `text` (caller texts ONECALL
  mid-call via `allow_demo=True`), `provider_accept`, `provider_decline`). The runner feeds caller
  turns through the orchestrator and executes provider actions through the real
  `dispatch.accept_offer` / `decline_offer` with the offer's real provider id, returning the
  transcript and a public-safe summary (booking, offers, incident, route, notifications,
  `inbound_sms`, suppressed handoff). The four personal-assistant scenarios are *Renew my passport*,
  *Driver's licence guide*, *Directions by SMS* and *Text a long address mid-call*.
- **Interactive simulator**: `POST /api/demo/sessions` → `POST /messages` runs one caller turn
  through the orchestrator; `POST /text` simulates the caller texting the ONECALL number (stored as
  an inbound SMS linked to the demo call, never via Twilio); response includes the reply and updated
  summary. When the summary has a `pending_offer`, the UI offers *Provider accepts* / *Provider
  declines* (`POST /provider-action`). `POST /end` closes the synthetic call.
- **Safety rails**: demo sessions use a dedicated orchestrator whose sender is `DemoModeSender`
  (records `simulated`, never touches real Twilio SMS even when configured); any `pending_handoff`
  produced by the agent (live emergency connect / directory call routing) is popped from state,
  stored as `demo_suppressed_handoff`, recorded as a system event and reported in the API response
  — **no real call is ever dialled from Demo Mode**. The router is only mounted when
  `DEMO_MODE=true`; otherwise `/api/demo/*` returns 404.

## 8. Real-time updates

`EventHub` (`app/events.py`) is an in-process pub/sub of `asyncio.Queue`s. Services publish
`dispatch_event`, `call.started`, `call.ended`, `conversation.message`, `provider.availability` etc.
The `/ws/events?token=<JWT>` endpoint authenticates admin/operations/provider users; providers only
receive events whose `provider_id` matches their own. The frontend subscribes and also polls REST as
a fallback, so a missed event is never fatal. This is why the backend runs **one uvicorn worker**;
horizontal scaling would replace the hub with Redis pub/sub or PostgreSQL `LISTEN/NOTIFY`.

## 9. Frontend

| Route | Audience | Highlights |
| --- | --- | --- |
| `/` | Callers / judges | Value proposition, illustrative call flow, service catalogue with live demo-provider counts, trust rules, booking lookup, demo console CTA, portal links |
| `/demo` | Callers / judges (Demo Mode) | 12 guided scenarios with one-click server-side runs, interactive phone-style call simulator with quick replies and a **Text ONECALL** composer mode (simulated inbound SMS linked to the call), provider accept/decline controls, live backend-state panel (booking, incident, notifications, texts sent during the call), link to tracking/ops |
| `/track/[id]` | Caller (capability URL from SMS) | Live status, ETA, provider, quote, event timeline, self-service cancel while eligible |
| `/provider` | Providers | Login, profile + services, availability switch, incoming offers with live countdown, accept (ETA) / decline, active jobs with next-step status buttons, history |
| `/ops` | Admin / operations | Overview stats, live & recent calls, dispatch activity, booking list + detail with offers/timeline/cancel, emergency incidents (simulated or live-connection state, acknowledge/close), provider directory with verification actions, **Directory tab** (call routes, contact directory, SMS knowledge library), audit trail |

All data is fetched from the real backend; there are no hardcoded dashboard values. Design tokens
live in `src/app/globals.css` (dark navy `ink` palette, `signal` teal accent, `warn`/`alert` tones).

## 10. Key design decisions & trade-offs

| Decision | Rationale |
| --- | --- |
| Conversation Relay directly (not TAC) | Fewer moving parts and Twilio resources, full control of state/latency, testable WebSocket protocol; rules allow it |
| Deterministic dispatch engine separate from the LLM | Guarantees approval gating, no fabricated acceptance, valid state transitions |
| Scripted adapter as first-class fallback | The complete lifecycle works and is testable without an API key; the LLM is an enhancement, not a single point of failure |
| Emergency rules before the LLM | Safety and latency; model cannot suppress or delay urgent guidance |
| Post-generation truth guard | Defence in depth against LLM hallucination |
| SQLite for dev/tests, PostgreSQL + PostGIS in Docker | Zero-setup tests; real geographic queries in production |
| Gazetteer geocoding | Deterministic, offline, testable Lagos demo locations; swap for a real geocoder in production |
| Money in integer minor units (kobo) | No floating-point money bugs |
| Single worker, in-process hub | Simplest reliable deployment on a small VPS; documented scaling path |
| Live emergency/routing via Conversation Relay `end` handoff + token-protected action endpoints | Rerouting the caller's leg needs no REST call; only outbound bridge legs use `calls.create`; TwiML callbacks are stateless (entity id + HMAC token) and survive restarts. Live modes are opt-in; default stays simulated. |
| Knowledge + directory in the database, seeded as labelled demo data | Honest defaults; operators can update directory numbers/active state via the ops API without code changes |

## 11. Adding a new service category

1. Add the service type to `ServiceType`, `SERVICE_CATEGORY_MAP`, `SERVICE_LABELS` (`app/enums.py`).
2. Add keywords to `_SERVICE_KEYWORDS` in `app/agent/rules.py`.
3. Seed providers with `provider_services` rows and a coverage radius (`app/seed.py`).
4. Add a gazetteer entry if the area is new (`app/services/location.py`).
5. Optionally extend the scripted adapter wording and `SERVICE_BLURBS` in the landing page.
6. The orchestrator, tools, booking state machine, offers, notifications, portals and dashboards
   need no changes — they are service-type agnostic.
