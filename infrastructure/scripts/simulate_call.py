"""Drive a simulated Twilio Conversation Relay call against a running ONECALL backend.

This speaks the same WebSocket protocol Twilio uses (``setup`` -> ``prompt`` -> ``text``
tokens), so you can exercise the complete voice flow from a terminal without a phone
number or Twilio credentials.

Usage:
    python infrastructure/scripts/simulate_call.py --scenario roadside
    python infrastructure/scripts/simulate_call.py --scenario emergency
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid

try:
    import websockets
except ImportError:  # pragma: no cover
    print("This script needs the 'websockets' package (installed with uvicorn[standard]).", file=sys.stderr)
    raise

SCENARIOS: dict[str, list[str]] = {
    "roadside": [
        "My car just broke down around Lekki-Epe Expressway. I need someone to come and help.",
        "Yes, I'm safe.",
        "Yes, please.",
        "Did they accept?",
    ],
    "electrician": [
        "I need an electrician today at Yaba.",
        "Yes, please.",
        "Any update?",
    ],
    "multi_intent": [
        "I need an electrician today, and I also want to know where I can get a nearby clinic appointment.",
        "I'm in Yaba.",
    ],
    "emergency": [
        "My father is having difficulty breathing.",
        "I'm in Yaba.",
    ],
    "fallback": [
        "My car just broke down around Lekki-Epe Expressway.",
        "Yes, I'm safe.",
        "Yes, please.",
    ],
}


async def run(url: str, phone: str, turns: list[str]) -> None:
    call_sid = "CA-sim-" + uuid.uuid4().hex[:10]
    async with websockets.connect(url) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "setup",
                    "sessionId": "VX-" + call_sid,
                    "accountSid": "AC-sim",
                    "callSid": call_sid,
                    "from": phone,
                    "to": "+15550001111",
                    "direction": "inbound",
                    "callStatus": "ringing",
                    "customParameters": {},
                }
            )
        )
        for turn in turns:
            print(f"CALLER : {turn}")
            await ws.send(json.dumps({"type": "prompt", "voicePrompt": turn, "last": True}))
            chunks: list[str] = []
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=30)
                message = json.loads(raw)
                if message.get("type") == "text":
                    chunks.append(message.get("token", ""))
                    if message.get("last"):
                        break
                elif message.get("type") == "error":
                    print("  relay error:", message.get("description"))
            print("ONECALL:", "".join(chunks).strip())
            print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws/relay", help="Conversation Relay WebSocket URL")
    parser.add_argument("--phone", default="+234-800-555-0199", help="Simulated caller phone number")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="roadside")
    parser.add_argument("--say", action="append", help="Custom turn (repeatable); overrides --scenario")
    args = parser.parse_args()

    turns = args.say if args.say else SCENARIOS[args.scenario]
    print(f"Simulating a call to {args.url} as {args.phone} (scenario: {args.scenario})\n")
    asyncio.run(run(args.url, args.phone, turns))
    print("Call ended.")


if __name__ == "__main__":
    main()
