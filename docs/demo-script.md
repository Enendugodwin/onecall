# ONECALL — Demo Script & Submission Pack

This document contains the four reproducible demonstrations, the three-minute video storyboard, and
the submission checklist with an honest status for each item.

All providers, prices and arrival estimates are **demonstration data**. Emergency escalation is
**simulated** and is always labelled as such in the voice reply and the dashboard.

---

## Demo A — Roadside rescue (main video demonstration)

**Preconditions:** backend + frontend running; open `/provider` logged in as
`lekki.motorcare@onecall.demo` (Lekki Motorcare, online) and `/ops` logged in as `ops@onecall.demo`
on a second screen/tab. Offer timeout is 45 seconds by default — accept promptly, or raise
`OFFER_TIMEOUT_SECONDS` while rehearsing.

| # | Who | Says / does | What should happen |
| --- | --- | --- | --- |
| 1 | Caller | Dials the ONECALL number | Greeting: *"Thanks for calling ONECALL. Tell me what you need help with."* |
| 2 | Caller | "My car just broke down around Lekki-Epe Expressway. I need someone to come and help." | *"Okay, a roadside mechanic near Lekki-Epe Expressway, Lagos. First, are you somewhere safe, away from moving traffic?"* Conversation starts immediately; `/ops` shows the live call. |
| 3 | Caller | "Yes, I'm safe." | *"Thanks. I have your location as Lekki-Epe Expressway, Lagos. I found two available demo providers near Lekki-Epe Expressway, Lagos. Lekki Motorcare (Demo) can come for 15,000 naira, with an estimated arrival of about 25 minutes if they accept. Should I send the request to Lekki Motorcare (Demo)?"* |
| 4 | Caller | "Yes, please." | *"Your request has been sent to Lekki Motorcare (Demo). They have 45 seconds to confirm — they haven't accepted yet. I'll send you a text as soon as they accept. You can ask me for an update at any time."* Booking `OC-XXXXXX` appears in `/ops` with status **Offer sent – awaiting provider**. |
| 5 | Caller | "Did they accept?" | *"The request is with Lekki Motorcare (Demo), but they haven't confirmed yet…"* (honest: no acceptance yet). |
| 6 | Provider | Opens `/provider` → Incoming offers → **Accept job** (ETA 25) | Offer disappears; **Active jobs** shows the job as *Provider accepted*. `/ops` updates live to **Provider accepted**. Simulated/real SMS confirmation is recorded. |
| 7 | Caller | "Did they accept?" | *"Good news — Lekki Motorcare (Demo) has accepted your request. They estimate arrival in about 25 minutes. Your booking reference is OC-XXXXXX. I've sent the confirmation to your phone."* |
| 8 | Provider / Ops | Provider clicks **Start driving** → **I've arrived** → **Start work** → **Complete job**; open `/track/<booking-id>` | Tracking page shows the provider, ETA, quote and the full event timeline; status ends as **Completed** and the caller receives the completion message. |
| 9 | Ops | `/ops` → Dispatch → select the booking | Offers list (#1 accepted), immutable dispatch timeline, caller masked phone, location, quote, ETA. |

**Automated equivalent:** `tests/test_e2e_roadside.py` drives this exact flow through the
Conversation Relay WebSocket and REST API.

---

## Demo B — Home services (electrician)

1. Caller: *"I need an electrician today at Yaba."*
   → *"I can help with that. I have your location as Yaba, Lagos. I found two available demo providers near Yaba, Lagos. Yaba Volt Electric (Demo) can come for 8,500 naira, with an estimated arrival of about 25 minutes if they accept. Should I send the request to Yaba Volt Electric (Demo)?"*
2. Caller: *"Yes, please."* → offer sent (not yet accepted).
3. Provider: sign in at `/provider` as `yaba.volt@onecall.demo`, accept the job with ETA 20.
4. Caller: *"Any update?"* → *"Good news — Yaba Volt Electric (Demo) has accepted your request. They estimate arrival in about 20 minutes. Your booking reference is …"*
5. Provider advances the job status; caller tracking shows completion.

Variations:
- **Location correction before approval:** after the options are offered, say *"Actually, I'm in Yaba"* → ONECALL re-searches and offers Surulere Breakdown Pros (Demo) instead.
- **Declining the quote:** say *"No, thanks"* → *"No problem, I won't send the request…"*; no booking is created.
- **Plumber / technician:** *"My kitchen pipe is leaking at Lekki Phase 1"* / *"My air conditioner isn't cooling in Yaba."*

---

## Demo C — Emergency (simulated escalation)

1. Caller: *"My father is having difficulty breathing."*
   → *"Call 112 or your local emergency number right now and stay on the line with them. Keep the person still and monitor their breathing. If they stop breathing and you are trained, start CPR. I've created a high-priority incident for our operations team. This is a simulated escalation for the demo; ONECALL has not contacted any emergency service. Where are you right now?"*
2. Caller: *"I'm in Yaba."*
   → *"Thank you. I've recorded your location as Yaba, Lagos and our operations team can see it. Call 112 or your local emergency number right now… This is a simulated escalation for the demo; ONECALL has not contacted any emergency service."*
3. Ops: `/ops → Emergencies` shows a red **Medical emergency** card with the **SIMULATED ESCALATION** badge, the guidance given, caller (masked), location, and **Acknowledge incident** / **Close incident** actions.

Safety guarantees shown: deterministic detection before any LLM/provider lookup; no diagnosis; no
claim that an ambulance was dispatched; permanent dashboard banner; incidents work even when every
provider is offline.

**Live connection (opt-in, when `EMERGENCY_CONNECT_MODE=transfer|bridge` + destinations + Twilio
REST credentials are configured):** ONECALL asks one location question at most, then says *"I'm
connecting you to {label} now"* (transfer) or *"I'm calling {label} for you now and connecting them
to you"* (bridge). The relay ends with `handoffData`; `/twiml/connect-action` either returns
`<Dial><Number>…</Number></Dial>` rerouting the caller's live call, or calls
`calls.create` on the caller's behalf and places both parties in a conference room. `/ops` shows
**LIVE CALL TRANSFER / LIVE CALLBACK BRIDGE** with dialing → connected → completed / failed /
cancelled. If nobody answers, the caller hears *"We could not connect you to {label}. Please call
112 directly now."* Only configure destinations you are authorised to call — never a public
emergency number for testing.

---

## Demo E — "I need to talk to GTBank customer support" (directory call routing)

1. Caller: *"I need to talk to GTBank customer support."*
   - **Default (simulated routing):** *"I found GTBank Customer Support (Demo) in the directory (demo entry). Live call routing isn't enabled in this demo, so I can't transfer your call. Their number is +15550100117."* Nothing is dialled.
   - **Live (`CALL_ROUTING_MODE=transfer`):** *"I'm connecting you to GTBank Customer Support (Demo) now. Please stay on the line."* → `handoffData {"kind":"route","route_id":…,"mode":"transfer"}` → `<Dial><Number>+1…</Number></Dial>` reroutes the caller.
   - **Live (`CALL_ROUTING_MODE=bridge`):** *"I'm calling GTBank Customer Support (Demo) for you now and connecting them to you. Please stay on the line."* → ONECALL dials the directory number, the responder hears *"Call from ONECALL. A caller would like to speak with GTBank Customer Support (Demo). Connecting you now."*, both join a conference.
2. `/ops → Directory`: call routing history shows the route with its real status; the **Contact directory** lists the seeded entries (`DEMO ENTRY`). The seeded numbers are fictional `+1 555 01xx` placeholders — update a contact with the verified official line via `PATCH /api/ops/directory/{id}` (or the API shown in `docs/deployment.md`) before expecting a real connection.

## Demo G — Demo Mode in the browser (no phone needed)

Open **`/demo`**:

1. **Guided scenarios** — click **Run** on any card (Roadside rescue, Electrician at Yaba, Provider
   declines → fallback, Location correction, Emergency (simulated), One call two needs, Talk to
   GTBank customer support, Recipe by SMS). The whole call runs server-side through the real
   orchestrator and tools; the transcript appears in the phone panel and the **Live backend state**
   panel shows the resulting booking (status, reference, provider, offers), incident, notifications
   and any suppressed handoff. The same booking and call appear in `/ops` (call marked *Demo Mode*).
2. **Interactive simulator** — press **Start demo call**, then type as the caller (or tap a quick
   line such as *"My car just broken down around Lekki-Epe Expressway."* → *"Yes, I'm safe."* →
   *"Yes, please."*). When an offer is pending, the **Provider offer waiting** box appears in the
   phone panel: press **Provider accepts** or **Provider declines** — these use the real booking
   engine, so the caller's next *"Did they accept?"* reflects the database truth. Press **End call**
   to close the synthetic call.
3. **Safety labels** — the page header shows **Demo mode**, the notice explains synthetic calls /
   simulated SMS / suppressed handoffs, and every demo call uses a fictional `+1 555 01xx` number.
   Running a scenario while live emergency/routing is configured shows *"Demo safety: a live handoff
   was suppressed — no real call was placed."*

## Demo F — "I want to cook a meal" (SMS information)

1. Caller: *"I want to cook a meal."* → *"I can text you a recipe. I have Beans Porridge, Egusi Soup, Jollof Rice, Nigerian Fried Rice, Pancakes or Tomato Stew. Which one would you like?"*
2. Caller: *"Jollof rice."*
   - **Twilio SMS configured:** *"Done — I've texted you the Jollof Rice recipe with the ingredients and steps. Enjoy!"* The SMS contains `[ONECALL demo info] Jollof Rice (serves 4). Ingredients: … Steps: …`.
   - **SMS not configured (simulated):** *"SMS delivery isn't connected in this demo, so I can't text it yet — but here are the ingredients for Jollof Rice: long-grain rice, ripe tomatoes, red bell pepper, …"* The attempt is recorded as `simulated`; the agent never claims a text arrived.
   - Also works directly: *"Text me the ingredients for pancakes."* → the SMS body is stored, labelled demo content; `/ops → Directory` lists the SMS information library.
   - **LLM-generated recipes / how-tos (when the hosted LLM agent is active):** ask for something not in the library, e.g. *"How do I cook pasta?"* → the agent first checks the library (`found=false` + candidate titles), then writes the SMS itself (title, ingredients + short steps, spoken summary) and calls the tool again; the backend validates it, saves it to the library with source **AI-GENERATED** (visible in `/ops → Directory`) and sends it labelled `[ONECALL AI-generated info]`. Asking again later serves the stored entry. Without an LLM key (scripted mode) unknown dishes get the candidate list instead — the scripted adapter never invents content.

---

## Demo D — Provider failure & fallback

1. Run Demo A steps 1–4. The offer goes to **Lekki Motorcare (Demo)**.
2. Provider (`lekki.motorcare@onecall.demo`): **Decline** (or simply wait 45 seconds for the offer to time out).
3. ONECALL immediately offers the job to the next ranked provider: **Ajah Express Mechanics (Demo)** (offer #2). `/ops` timeline shows *Provider declined* → *Finding the next provider* → *Offer sent to next provider*.
4. Caller: *"Any update?"* → *"The first provider didn't take the request, so I've offered it to Ajah Express Mechanics (Demo). They haven't confirmed yet. I'll let you know as soon as they respond."*
5. Provider (`ajah.mechanics@onecall.demo`) accepts → caller hears *"Ajah Express Mechanics (Demo) has accepted your request…"*.
6. If all suitable providers decline/time out, the booking becomes **Expired**, the service request is escalated, the caller is told honestly and a human escalation event is queued.

---

## Demo — One number, multiple needs

Caller: *"I need an electrician today, and I also want to know where I can get a nearby clinic appointment."*
→ asks which area of Lagos; caller: *"I'm in Yaba."* → presents Yaba Volt Electric options **and** the demo clinic information (clearly labelled as demo information; healthcare booking is not yet available). In hosted-LLM mode the model handles both intents with the same tools.

---

## Three-minute video storyboard

| Time | Shot | Content |
| --- | --- | --- |
| 0:00–0:15 | **Start with the call** | Phone ringing, caller speaks, ONECALL answers live. No logo animation. |
| 0:15–0:55 | Problem & intelligence | Breakdown at Lekki-Epe Expressway → safety check → location → demo providers + quote. |
| 0:55–1:30 | **Actual dispatch** | Caller says "Yes, please." Offer appears in the provider portal; provider accepts; caller hears the confirmation; tracking link page. |
| 1:30–2:00 | Operations dashboard | Live booking, offers (#1 accepted), timeline, masked caller, notification delivery. |
| 2:00–2:25 | Emergency capability | "My father is having difficulty breathing." → 112 guidance → incident card labelled **SIMULATED ESCALATION**. State clearly it is a simulation. |
| 2:25–2:50 | Innovation & impact | One number, multiple needs (electrician + clinic); approvals enforced by backend; no invented acceptance. |
| 2:50–2:58 | Closing | Brand + **"ONECALL. One Number. One Call. Help Comes to You."** |

Recording checklist:
- Use a real Twilio call (phone audio + screen recorded together; e.g. phone on speaker next to a screen recording, or a call-recording setup with consent).
- Keep it under 3:00; the live call must appear within the first 10–15 seconds.
- Captions for narration; no copyrighted music or third-party logos without permission.
- Upload publicly to YouTube (not "unlisted").

---

## Submission checklist (honest status)

| Item | Status |
| --- | --- |
| Register for the Twilio Voice AI Hackathon on Devpost | ☐ To do by you (account action) |
| Twilio integration (Conversation Relay implemented and protocol-tested) | ✅ Code complete, tested with a simulated Twilio WebSocket client — ☐ not yet verified against a live Twilio call (needs your Twilio credentials/number) |
| Live phone number configured | ☐ Needs Twilio account + public HTTPS/WSS URL (`docs/deployment.md` §3) |
| Public source repository | ☐ Code is committed locally with git; create the public GitHub repo and push (`gh repo create` or GitHub UI) |
| Open-source license at repo root | ✅ MIT (`LICENSE`) |
| README with setup, architecture, features, env vars, tests | ✅ `README.md` + `docs/` |
| Architecture diagram | ✅ Mermaid diagrams in `docs/architecture.md` |
| Provider portal (accept/decline/ETA/status) | ✅ Implemented and browser-verified; covered by API/E2E tests |
| Operations dashboard (bookings, incidents, providers, audit, live updates) | ✅ Implemented and browser-verified |
| Automated tests | ✅ 162 backend tests passing (offline); frontend `next build` passes |
| Public YouTube demo (under 3 minutes) | ☐ Record after the Twilio number is live |
| Devpost description | ✅ Draft in `docs/devpost-submission.md` (add final links) |
| Judges' test access (phone number or hosted outbound trigger, credentials) | ☐ Deploy with `docker compose`, add Twilio number, list demo accounts in Devpost |
| Hosted deployment (Oracle Cloud or similar) | ☐ Compose files ready; not yet deployed (no Docker engine in the build environment) |
