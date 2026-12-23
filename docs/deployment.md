# ONECALL — Deployment Guide

ONECALL ships as a single-host Docker Compose stack designed to fit a small VPS (for example an
Oracle Cloud Always Free Ampere/AMD instance or any 2 GB RAM Linux box):

| Service | Image | Notes |
| --- | --- | --- |
| `db` | `postgis/postgis:16-3.4` | PostgreSQL + PostGIS, persistent volume `onecall_pgdata` |
| `backend` | built from `backend/Dockerfile` | runs `alembic upgrade head`, seeds demo data, then one uvicorn worker on `:8000` |
| `frontend` | built from `frontend/Dockerfile` | Next.js standalone server on `:3000` |
| `nginx` | `nginx:1.27-alpine` | single public entry point; proxies `/`, `/api/`, `/twiml`, `/voice/`, `/ws/` |

> **Verification note:** the Compose stack and Dockerfiles were authored against the tested backend
> and a successful `next build`, but this build environment had no Docker engine, so the images have
> not been built or run here. Follow the steps below and check `docker compose ps` / logs.

## 1. Local development (no Docker)

**Backend** (Python 3.11+; tested on 3.12):

```bash
cd backend
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m app.seed                                   # creates data/onecall.db + demo data (idempotent)
uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

Defaults: SQLite database at `backend/data/onecall.db`, LLM in scripted mode, notifications simulated,
signature validation inactive because no Twilio auth token is set.

**Frontend** (Node 22.13+; tested on 24):

```bash
cd frontend
npm install
echo "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000" > .env.local   # dev only: browser calls API cross-origin
npm run dev                                                       # http://localhost:3000
```

Open <http://localhost:3000> (landing / caller), `/provider` (provider portal), `/ops` (operations
dashboard). The backend's default `CORS_ORIGINS` allows `http://localhost:3000` and
`http://127.0.0.1:3000`. You can also use relative URLs by putting the dev servers behind a reverse
proxy, or set `CORS_ORIGINS` to whatever origin you use.

**Demo accounts** (created by `python -m app.seed`; password = `DEMO_PASSWORD`, default
`OneCall-Demo-2027!`):

| Portal | Email | Role |
| --- | --- | --- |
| Operations | `ops@onecall.demo` | operations |
| Operations | `admin@onecall.demo` | admin |
| Provider — Lekki Motorcare (mechanic) | `lekki.motorcare@onecall.demo` | provider |
| Provider — Ajah Express Mechanics (fallback mechanic) | `ajah.mechanics@onecall.demo` | provider |
| Provider — Lekki PowerFix Electricians | `powerfix.electricians@onecall.demo` | provider |
| Provider — Yaba Volt Electric | `yaba.volt@onecall.demo` | provider |
| Provider — Lekki Towing & Recovery | `lekki.towing@onecall.demo` | provider |
| Provider — Ajah Heavy Tow | `ajah.towing@onecall.demo` | provider |

Every demo provider has an account following the same pattern (`<login>@onecall.demo`); the full list
is in `backend/app/seed.py`.

## 2. Docker Compose (VPS or any Docker host)

```bash
git clone <your-repo-url> onecall && cd onecall
cp .env.example .env
# Edit .env: PUBLIC_BASE_URL, JWT_SECRET, POSTGRES_PASSWORD, DEMO_PASSWORD, Twilio + LLM keys
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8080/api/health
```

What happens on first start:

1. `db` initialises PostgreSQL with PostGIS and becomes healthy.
2. `backend` runs `alembic upgrade head` (creates tables; executes `CREATE EXTENSION IF NOT EXISTS postgis`
   on PostgreSQL), runs the idempotent demo seed when `SEED_DEMO_DATA=true`, then starts uvicorn.
3. `frontend` starts the standalone Next.js server.
4. `nginx` publishes port `ONECALL_HTTP_PORT` (default `8080`) and routes everything to the right
   service, including WebSocket upgrades for `/ws/relay` and `/ws/events`.

`NEXT_PUBLIC_API_BASE` must stay **empty** for the Compose deployment so the browser uses same-origin
URLs (`/api/...`, `/ws/events`).

### TLS (required for Twilio)

Twilio requires HTTPS for webhooks and `wss://` for Conversation Relay, and `PUBLIC_BASE_URL` must be
the public HTTPS origin. Pick one:

- **Caddy in front (simplest):** point a domain at the VPS, open ports 80/443, and run Caddy with
  `reverse_proxy 127.0.0.1:8080`; Caddy obtains and renews certificates automatically.
- **Certbot + nginx:** install nginx + certbot on the host to terminate TLS and proxy to
  `127.0.0.1:8080`, or add certificates to a wrapper nginx container.
- **Cloud load balancer:** terminate TLS at the provider and forward to the instance port.

Then set `PUBLIC_BASE_URL=https://onecall.yourdomain.com` in `.env` and
`docker compose up -d backend`.

> Oracle Cloud notes: open ingress for TCP 80/443 (and 8080 only for testing) in the VCN security
> list **and** the instance firewall (`iptables`/`firewalld` on Oracle Linux/Ubuntu images). On Ampere
> ARM64 all images above are multi-arch. 1–2 GB RAM is sufficient; the hosted LLM is an external API.

### Backups

The only stateful volume is `onecall_pgdata`.

```bash
# Logical backup
docker compose exec -T db pg_dump -U onecall onecall | gzip > onecall-$(date +%F).sql.gz
# Restore
gunzip -c onecall-YYYY-MM-DD.sql.gz | docker compose exec -T db psql -U onecall onecall
```

Schedule this with cron and copy the archive off-host. Also back up `.env` in a secret store.

### Updating

```bash
git pull
docker compose up -d --build
docker compose logs -f backend
```

Migrations run automatically before the backend starts.

### Monitoring

- `GET /api/health` (and `/healthz`) returns status, database connectivity, active LLM mode,
  notifications mode, signature-validation state and whether PostGIS or haversine search is active.
- Container health checks: backend (HTTP health), db (`pg_isready`), frontend (HTTP `/`).
- Logs are structured lines on stdout: `docker compose logs -f backend frontend nginx`.
- The operations dashboard shows live calls, dispatch events and failures (notifications table keeps
  delivery failures).

## 3. Connecting a real Twilio phone number

Prerequisites: a Twilio account (Conversation Relay requires accepting the **Predictive and
Generative AI/ML Features Addendum** — in the Console: *Voice → Settings → Privacy & Security*), a
Twilio phone number with Voice capability, and a public HTTPS/WSS endpoint (VPS domain or a tunnel).

### Twilio credentials: Auth Token vs API Key

- **REST calls** (SMS confirmations, outbound bridge calls, status checks) work with either
  `TWILIO_AUTH_TOKEN` or `TWILIO_API_KEY` + `TWILIO_API_SECRET` (plus `TWILIO_ACCOUNT_SID`). An API
  key cannot discover its own Account SID (Twilio error 70004), so `TWILIO_ACCOUNT_SID` (AC…) must be
  set explicitly.
- **`X-Twilio-Signature` validation** requires the account Auth Token. With an API key only, set
  `TWILIO_VALIDATE_SIGNATURES=false` and rely on the token-protected action URLs; enable it as soon as
  the Auth Token is available (recommended).
- Never commit `.env`; rotate keys shared in chat.

### Demo Mode in production

`DEMO_MODE=true` (default) exposes `/api/demo/*` and `/demo`: visitors can create synthetic demo
calls and bookings in your database without auth. That is ideal for hackathon judging. For a real
launch set `DEMO_MODE=false` in `.env` and restart the backend — the endpoints then return 404 and
the `/demo` page shows "Demo mode is disabled on this server".

### Optional: live emergency connection and call routing

Defaults are `simulated` (no external call). To enable real connections:

```dotenv
# emergency: transfer = reroute the caller's live call; bridge = ONECALL calls them on the caller's behalf
EMERGENCY_CONNECT_MODE=transfer            # or bridge, or simulated (default)
EMERGENCY_DESTINATION_NUMBERS=+234XXXXXXXXXX,+234YYYYYYYYYY
EMERGENCY_DESTINATION_LABEL=Lagos Safety Desk
EMERGENCY_DIAL_TIMEOUT_SECONDS=25

# business support routing from the contact directory ("talk to GTBank customer support")
CALL_ROUTING_MODE=simulated                # or transfer / bridge
```

Requirements for live modes: `TWILIO_ACCOUNT_SID` + REST credentials (Auth Token or API Key + secret)
+ `TWILIO_PHONE_NUMBER`, plus for emergency at least one valid E.164 destination. If anything is
missing the backend logs a warning and stays in simulated mode. The public URL (`PUBLIC_BASE_URL`)
must be reachable by Twilio — it is embedded in the handoff TwiML (dial action, responder TwiML,
status callbacks).

**Before enabling:**
- Only use destination numbers you are authorised to call. Do not point this at an emergency number
  (112/911/etc.) without an explicit agreement with that PSAP/agency — automated and test calls to
  emergency lines are harmful and may be illegal.
- Directory entries seeded with `(Demo)` names use fictional `+1 555 01xx` numbers. Update them via
  the ops API before enabling `CALL_ROUTING_MODE`:

  ```bash
  TOKEN=$(curl -s -X POST https://your-host/api/auth/login -H 'Content-Type: application/json' \
    -d '{"email":"ops@onecall.demo","password":"<DEMO_PASSWORD>"}' | jq -r .access_token)
  curl -s https://your-host/api/ops/directory -H "Authorization: Bearer $TOKEN"      # find the contact id
  curl -s -X PATCH https://your-host/api/ops/directory/<id> -H "Authorization: Bearer $TOKEN" \
    -H 'Content-Type: application/json' \
    -d '{"phone_numbers":["+234XXXXXXXXXX"],"description":"Verified official support line"}'
  ```

### Local tunnel for testing

```bash
ngrok http 8000
# or: cloudflared tunnel --url http://localhost:8000
```

The quick tunnel URL changes on restart: update `PUBLIC_BASE_URL` in `backend/.env`, restart the
backend, and make sure the Twilio number's voice webhook points at the same host (`/twiml`).
Free ngrok/cloudflared random URLs are for demos only.

### Environment variables

```dotenv
PUBLIC_BASE_URL=https://your-public-host
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_PHONE_NUMBER=+1XXXXXXXXXX
TWILIO_VALIDATE_SIGNATURES=true
# Optional (only if you want a specific voice/transcription provider):
# TWILIO_TTS_PROVIDER=Google
# TWILIO_VOICE=en-US-Chirp3-HD-Aoede
# TWILIO_TRANSCRIPTION_PROVIDER=Deepgram
# TWILIO_LANGUAGE=en-US
OPENAI_API_KEY=sk-...          # optional; enables the hosted LLM + tool calling
LLM_MODEL=gpt-4o-mini
```

### Twilio Console

1. **Phone number → Configure** (or build a TwiML App and attach it to the number):
   - *A call comes in*: **Webhook**, `POST`, `https://your-public-host/twiml`
   - Optional *Call status changes*: `POST https://your-public-host/voice/status`
   - *Messaging → A message comes in* (same number page, or Messaging → Services): **Webhook**,
     `POST`, `https://your-public-host/twilio/sms` — lets callers text a long address/detail to
     ONECALL during a call. Keep `TWILIO_AUTH_TOKEN` set so the SMS webhook is signature-validated.
2. Save, then call the number from any phone. Twilio fetches `/twiml`, which returns
   `<Connect><ConversationRelay url="wss://your-public-host/ws/relay" ...>` and opens the WebSocket.
3. Watch the live call in `/ops` and the offer in `/provider` (open the provider portal on a second
   device or tab to accept within 45 seconds).
4. Try the personal-assistant moments on the same call: *"I need to renew my passport"* → *"Text me
   the checklist"* (SMS checklist arrives; the SMS auto-reply only sends if the Messaging webhook is
   configured), *"Please text me the directions"* after a provider accepts, and while on the call
   text your address to the ONECALL number then say *"I've texted you the address."*

### Troubleshooting a real call

| Symptom | Likely cause |
| --- | --- |
| Twilio error 11200 / 403 on `/twiml` | `PUBLIC_BASE_URL` does not match the URL Twilio called (scheme/host/port), so signature validation fails. Fix `PUBLIC_BASE_URL` or temporarily set `TWILIO_VALIDATE_SIGNATURES=false` for diagnosis only. |
| Call connects then drops with Conversation Relay error | WebSocket could not be reached: confirm `/ws/` proxies upgrades (nginx config) and TLS is valid; check `docker compose logs backend` for `WebSocket /ws/relay`. |
| Caller hears the greeting then silence | Backend cannot create the conversation: check backend logs; confirm the tunnel/VPS reaches the backend; check `LLM_MODE` (scripted mode needs no key). |
| Twilio error on invalid voice/provider | The `ttsProvider`/`voice` combination is unsupported; leave the defaults (`Google` / `en-US-Chirp3-HD-Aoede`) or use a voice documented for Conversation Relay. |
| No SMS arrives | With Twilio credentials set, SMS is sent from `TWILIO_PHONE_NUMBER` (trial accounts can only text verified numbers). Check `/api/ops/*` is not needed — inspect the `notifications` table / logs for `failed`. Without credentials, notifications are recorded as `simulated`. |
| Texting the ONECALL number does nothing / 404 | The number's **Messaging → A message comes in** webhook must point at `https://your-public-host/twilio/sms` (POST). If `TWILIO_AUTH_TOKEN` is set, `PUBLIC_BASE_URL` must match the URL Twilio called or signature validation returns 403. Without a stored profile/account SID you can still test locally with `POST http://127.0.0.1:8000/twilio/sms` (form `From`, `To`, `Body`, `MessageSid`). |
| Government guide / directions SMS says it couldn't send | SMS delivery is simulated (no Twilio credentials) or failed; the agent reads the official URL / address aloud instead. Configure Twilio + a trial-verified caller number to receive real texts. |
| Trial account limitation | Some Conversation Relay features/providers may be unavailable on trial accounts; upgrade the account or adjust provider/voice settings. |

### LLM configuration

- Any OpenAI-compatible chat-completions endpoint works: set `OPENAI_API_KEY`, optionally
  `OPENAI_BASE_URL` and `LLM_MODEL`.
- `LLM_MODE=auto` (default): hosted LLM when the key is present, otherwise the local scripted adapter.
- `LLM_MODE=scripted`: never call an LLM (deterministic adapter). `LLM_MODE=openai`: require the LLM;
  if a call fails the backend still falls back to the adapter for that turn.
- If the model returns malformed tool calls or claims something untrue, the backend validates
  arguments and the reply guard corrects acceptance/emergency claims.

## 4. Alerting the caller: SMS

Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` to enable real SMS confirmations,
fallback notices, cancellations and completion messages. Every attempt is recorded in `notifications`
(`sent` / `failed` / `simulated`). Failures never break booking acceptance.

## 5. Security hardening before going public

See `docs/security.md` §4. At minimum: strong `JWT_SECRET`, strong `DEMO_PASSWORD` or
`SEED_DEMO_DATA=false`, TLS everywhere, firewall limiting ports to 80/443 (and SSH), and PostgreSQL
not published on the host (Compose exposes it only to the internal network).
