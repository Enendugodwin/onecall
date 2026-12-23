# ONECALL — Demo Script & Submission Pack

This document contains the reproducible demonstrations (voice call first — that is the product),
the three-minute video storyboard, and the submission checklist with an honest status for each
item. Every scripted line below is what the offline scripted adapter says; with the hosted LLM
active the wording varies but the tool-backed facts are the same.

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
   GTBank customer support, Recipe by SMS, Renew my passport, Driver's licence guide, Directions by
   SMS, Text a long address mid-call). The whole call runs server-side through the real
   orchestrator and tools; the transcript appears in the phone panel and the **Live backend state**
   panel shows the resulting booking (status, reference, provider, offers), incident, notifications,
   texts sent during the call and any suppressed handoff. The same booking and call appear in
   `/ops` (call marked *Demo Mode*).
2. **Interactive simulator** — press **Start demo call**, then type as the caller (or tap a quick
   line such as *"My car just broke down around Lekki-Epe Expressway."* → *"Yes, I'm safe."* →
   *"Yes, please."*). Switch the composer to **Text ONECALL** to simulate the caller texting a long
   address mid-call (stored, linked to the call, shown under **Texts sent during the call**), then
   switch back to **Talk on call** and say *"I've texted you the address."* When an offer is
   pending, the **Provider offer waiting** box appears in the phone panel: press **Provider
   accepts** or **Provider declines** — these use the real booking engine, so the caller's next
   *"Did they accept?"* reflects the database truth. Press **End call** to close the synthetic
   call.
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

## Demo H — Government service guide + SMS (personal assistant on the same call)

1. Caller: *"I need to renew my passport."*
   → ONECALL reads the curated guide: *"You can renew or re-issue a Nigerian passport on the official NIS passport portal. Apply and pay online, book an appointment, and attend the passport office for biometrics; … It's handled by the Nigeria Immigration Service (NIS). For example, you'll need: Old passport (or a police report if it was lost). I can text you the full checklist and the official link — just say 'text me the checklist'."*
2. Caller: *"Text me the checklist."*
   - **Twilio SMS configured:** the caller receives `[ONECALL guide] Passport renewal or re-issue (Nigeria Immigration Service (NIS)). Documents: Old passport (or a police report if it was lost); National Identification Number (NIN); … Steps: 1) Start a renewal or re-issue application on the official NIS passport portal (passport.immigration.gov.ng). … Official portal: https://passport.immigration.gov.ng. Confirm details on the official portal.` Reply: *"Done — I've texted you the Passport renewal or re-issue checklist with the official link. Confirm details on the official portal before paying or travelling."*
   - **SMS simulated/failed:** *"I can't send a text right now, so here's the short version for Passport renewal or re-issue from the Nigeria Immigration Service (NIS). You'll need: Old passport (or a police report if it was lost). Apply on the official portal at https://passport.immigration.gov.ng, and confirm all details there."* The attempt is recorded as `simulated`.
3. Variations: *"I need a drivers license."* → FRSC new-licence guide (`nigeriadriverslicence.frsc.gov.ng`); *"Text me the link."* → only `[ONECALL official link] New driver's licence (Federal Road Safety Corps (FRSC)) — https://nigeriadriverslicence.frsc.gov.ng. Curated guide only; confirm details on the official portal.`; *"I want to register a business name."* (CAC), *"I need a TIN."* (FIRS), *"How do I get my NIN?"* (NIMC).
4. What ONECALL will not do: invent a fee amount, document, office or processing time; ask for card/bank details; or claim a text was sent when delivery is `simulated`/`failed`. The guides are curated summaries, not an official government feed; every reply and SMS points to the official portal. For a service with no stored guide the agent says so plainly instead of guessing.

**Demo Mode equivalent:** cards **Renew my passport** and **Driver's licence guide** on `/demo`. Tests: `test_demo_mode.py`, `test_personal_assistant.py`.

## Demo I — Directions & tracking links by SMS (after the provider accepts)

1. Run Demo A steps 1–6 so **Lekki Motorcare (Demo)** has accepted.
2. Caller: *"Please text me the directions."*
   - **Twilio SMS configured:** the caller receives `ONECALL directions to Lekki Motorcare (Demo): Lekki-Epe Expressway, Lagos Open in Maps (directions): https://www.google.com/maps/dir/?api=1&origin=6.435000,3.520000&destination=6.441000,3.518000 . Map pin: https://www.google.com/maps/search/?api=1&query=6.441000,3.518000` (origin = the caller's service location; the link opens Google Maps navigation).
   - **Simulated:** *"I can't send a text right now, but Lekki Motorcare (Demo) is at Lekki-Epe Expressway, Lagos. Open this map link for directions: https://www.google.com/maps/dir/?api=1&origin=…&destination=…"*
   - Before acceptance (offer still pending): *"No provider is assigned to your booking yet, so I don't have directions to send. Once a provider accepts the job, I can text you the directions and a map link."* Nothing is sent.
3. Caller: *"Text me the tracking link."* → `ONECALL: Track booking OC-XXXXXX here: https://<PUBLIC_BASE_URL>/track/<booking-id>` (simulated: reads the link aloud). The tracking link uses `PUBLIC_BASE_URL` (or `FRONTEND_BASE_URL` when set).
4. Say *"Please text me the directions."* before any provider accepts → the honest "no provider is assigned" reply, and `send_directions_sms` returns `no_provider_assigned`.

**Demo Mode equivalent:** card **Directions by SMS**.

## Demo J — Caller texts a long address during the call

Precondition for real Twilio: the number's **Messaging → A message comes in** webhook points at `POST https://<host>/twilio/sms` (see `docs/deployment.md`).

1. Caller (on the live call): *"I need a plumber."*
   → *"I can help arrange a plumber. Which area of Lagos are you in? For example, Yaba, Lekki, or Ikeja."*
2. Caller texts the ONECALL number from their phone: `24 Herbert Macaulay Way, Yaba, Lagos`.
   Twilio posts the SMS to `/twilio/sms`; the backend stores it in `sms_messages`, links it to the caller's active call/conversation, appends a `caller_sms` event, and auto-replies: *"ONECALL: got your message — it's now part of your call. Tell the assistant you've sent it."* (`GET /api/ops/sms` with an ops token shows it.)
3. Caller: *"I've texted you the address."*
   → *"Got your text — I have your location as Yaba, Lagos. I found two available demo providers near Yaba, Lagos. Yaba Pipeworks Plumbing (Demo) can come for 7,500 naira, with an estimated arrival of about 25 minutes if they accept. Should I send the request to Yaba Pipeworks Plumbing (Demo)?"*
4. Caller: *"Yes, please."* → offer sent. (With the hosted LLM the SMS also appears in the model's conversation as `[SMS the caller just sent to ONECALL] …` and the agent can call `get_caller_messages` / `capture_location` with the text.)
5. Texts sent during a call count for the personal-assistant memory too: after a provider search, the caller's last location is saved for next time ("Use my last location.").

**Demo Mode equivalent:** card **Text a long address mid-call**, or in the interactive simulator switch the composer to **Text ONECALL**, send `24 Herbert Macaulay Way, Yaba, Lagos`, then switch back to **Talk on call** and say *"I've texted you the address."*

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
| 2:25–2:45 | Personal assistant on the same call | "I need to renew my passport." → guide summary → "Text me the checklist." (SMS arrives while still on the call). Then "Please text me the directions." → map link. Optionally text a long address mid-call and hear ONECALL use it. |
| 2:45–2:53 | Innovation & impact | One number, multiple needs (electrician + clinic + government guides + SMS links + texts during the call); approvals enforced by backend; no invented acceptance. |
| 2:53–2:58 | Closing | Brand + **"ONECALL. One Number. One Call. Help Comes to You."** |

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
| Live phone number configured | ☐ Needs Twilio account + public HTTPS/WSS URL (`docs/deployment.md` §3); voice webhook → `/twiml`, Messaging webhook → `/twilio/sms` |
| Public source repository | ✅ Public at <https://github.com/Enendugodwin/onecall> (MIT, pushed 2026-12-23; history scanned — no `.env`, databases or secrets tracked) |
| Open-source license at repo root | ✅ MIT (`LICENSE`) |
| README with setup, architecture, features, env vars, tests | ✅ `README.md` + `docs/` |
| Architecture diagram | ✅ Mermaid diagrams in `docs/architecture.md` |
| Provider portal (accept/decline/ETA/status) | ✅ Implemented and browser-verified; covered by API/E2E tests |
| Operations dashboard (bookings, incidents, providers, audit, live updates) | ✅ Implemented and browser-verified |
| Automated tests | ✅ 184 backend tests passing (offline); frontend `next build` passes |
| Public YouTube demo (under 3 minutes) | ☐ Record after the Twilio number is live |
| Devpost description | ✅ Draft in `docs/devpost-submission.md` (add final links) |
| Judges' test access (phone number or hosted outbound trigger, credentials) | ☐ Deploy with `docker compose`, add Twilio number, list demo accounts in Devpost |
| Hosted deployment (Oracle Cloud or similar) | ☐ Compose files ready; not yet deployed (no Docker engine in the build environment) |
