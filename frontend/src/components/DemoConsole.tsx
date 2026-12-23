"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Brand } from "@/components/Brand";
import { SiteFooter } from "@/components/SiteChrome";
import { StatusBadge } from "@/components/StatusBadge";
import { AlertIcon, ArrowRightIcon, PhoneIcon, RefreshIcon } from "@/components/icons";
import { ApiError, api } from "@/lib/api";
import { formatDateTime, titleCase } from "@/lib/format";
import type {
  DemoInboundSms,
  DemoProviderActionResponse,
  DemoScenario,
  DemoScenarioRunResponse,
  DemoScenariosResponse,
  DemoSayResponse,
  DemoSessionStart,
  DemoSummary,
  DemoTranscriptItem,
} from "@/lib/types";

const QUICK_LINES = [
  "My car just broke down around Lekki-Epe Expressway.",
  "Yes, I'm safe.",
  "Yes, please.",
  "Did they accept?",
  "I need to renew my passport.",
  "Text me the checklist.",
  "Please text me the directions.",
  "I've texted you the address.",
  "I want to cook a meal.",
  "I need to talk to GTBank customer support.",
];

type BubbleRole = "caller" | "caller_sms" | "oncall" | "provider" | "system";

function fromTranscript(item: DemoTranscriptItem): Bubble {
  const role: BubbleRole =
    item.role === "caller" || item.role === "oncall" || item.role === "provider" ? item.role : "system";
  return { role, text: item.text };
}

interface Bubble {
  role: BubbleRole;
  text: string;
}

export function DemoConsole() {
  const [meta, setMeta] = useState<DemoScenariosResponse | null>(null);
  const [disabled, setDisabled] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const [summary, setSummary] = useState<DemoSummary | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [phoneMasked, setPhoneMasked] = useState("");
  const [ended, setEnded] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [composerMode, setComposerMode] = useState<"say" | "text">("say");
  const [activeTitle, setActiveTitle] = useState<string | null>(null);

  const loadCatalogue = useCallback(async () => {
    setLoadError(null);
    try {
      const data = await api<DemoScenariosResponse>("/api/demo/scenarios");
      setMeta(data);
      setDisabled(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setDisabled(true);
      } else {
        setLoadError(err instanceof Error ? err.message : "Could not load Demo Mode.");
      }
    }
  }, []);

  useEffect(() => {
    void loadCatalogue();
  }, [loadCatalogue]);

  const startCall = useCallback(async () => {
    if (!meta) return;
    setBusy("start");
    setError(null);
    try {
      const started = await api<DemoSessionStart>("/api/demo/sessions", { method: "POST" });
      setSessionId(started.session_id);
      setPhoneMasked(started.phone_masked);
      setEnded(false);
      setSummary(null);
      setActiveTitle(null);
      setBubbles([{ role: "oncall", text: started.greeting }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start a demo call.");
    } finally {
      setBusy(null);
    }
  }, [meta]);

  const runScenario = useCallback(async (scenario: DemoScenario) => {
    setBusy(`run:${scenario.id}`);
    setError(null);
    try {
      const result = await api<DemoScenarioRunResponse>(
        `/api/demo/scenarios/${encodeURIComponent(scenario.id)}/run`,
        { method: "POST" },
      );
      setSessionId(result.session_id);
      setPhoneMasked(result.phone_masked);
      setActiveTitle(scenario.title);
      setEnded(true);
      setSummary(result.summary);
      setBubbles(result.transcript.map(fromTranscript));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not run that scenario.");
    } finally {
      setBusy(null);
    }
  }, []);

  const sendMessage = useCallback(
    async (raw?: string) => {
      const text = (raw ?? input).trim();
      if (!text || !sessionId || ended || busy) return;
      setBusy("send");
      setError(null);
      setBubbles((prev) => [...prev, { role: "caller", text }]);
      setInput("");
      try {
        const result = await api<DemoSayResponse>(
          `/api/demo/sessions/${sessionId}/messages`,
          { method: "POST", body: { text } },
        );
        setBubbles((prev) => {
          const next: Bubble[] = [...prev, { role: "oncall", text: result.reply }];
          if (result.suppressed_handoff) {
            next.push({
              role: "system",
              text: "Demo safety: ONECALL requested a live handoff, but Demo Mode suppressed it — no real call was placed.",
            });
          }
          return next;
        });
        setSummary(result.summary);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Could not send that message.";
        setBubbles((prev) => [...prev, { role: "system", text: message }]);
      } finally {
        setBusy(null);
      }
    },
    [input, sessionId, ended, busy],
  );

  const sendCallerText = useCallback(
    async (raw?: string) => {
      const text = (raw ?? input).trim();
      if (!text || !sessionId || ended || busy) return;
      setBusy("text");
      setError(null);
      setBubbles((prev) => [...prev, { role: "caller_sms", text }]);
      setInput("");
      try {
        const result = await api<DemoInboundSms>(`/api/demo/sessions/${sessionId}/text`, {
          method: "POST",
          body: { text },
        });
        setBubbles((prev) => [
          ...prev,
          {
            role: "system",
            text: result.linked_to_call
              ? "SMS received by ONECALL (simulated in Demo Mode) and linked to this call. Tell the assistant you've sent it."
              : "SMS stored (simulated in Demo Mode), but no active call was found to link it to.",
          },
        ]);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Could not send that text.";
        setBubbles((prev) => [...prev, { role: "system", text: message }]);
      } finally {
        setBusy(null);
      }
    },
    [input, sessionId, ended, busy],
  );

  const providerAction = useCallback(
    async (action: "accept" | "decline") => {
      if (!sessionId || busy) return;
      setBusy(action);
      setError(null);
      try {
        const result = await api<DemoProviderActionResponse>(
          `/api/demo/sessions/${sessionId}/provider-action`,
          { method: "POST", body: { action } },
        );
        setBubbles((prev) => [
          ...prev,
          { role: "provider", text: `Demo provider action — ${result.message}` },
        ]);
        setSummary(result.summary);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Provider action failed.");
      } finally {
        setBusy(null);
      }
    },
    [sessionId, busy],
  );

  const endCall = useCallback(async () => {
    if (!sessionId || ended || busy) return;
    setBusy("end");
    setError(null);
    try {
      const result = await api<{ ok: boolean; summary: DemoSummary }>(
        `/api/demo/sessions/${sessionId}/end`,
        { method: "POST" },
      );
      setEnded(true);
      setSummary(result.summary);
      setBubbles((prev) => [
        ...prev,
        {
          role: "system",
          text: "Call ended — this synthetic call is marked completed in the operations dashboard.",
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not end the call.");
    } finally {
      setBusy(null);
    }
  }, [sessionId, ended, busy]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (composerMode === "text") {
      void sendCallerText();
    } else {
      void sendMessage();
    }
  }

  const canType = Boolean(sessionId) && !ended && busy === null;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="tw-topbar">
        <div className="container-page flex h-16 items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Brand />
            <span className="chip hidden border-warn-400/30 text-warn-300 sm:inline-flex">Demo mode</span>
          </div>
          <div className="flex items-center gap-2">
            <Link href="/" className="btn-ghost btn-sm">
              Home
            </Link>
            <Link href="/ops" className="btn-ghost btn-sm">
              Operations
            </Link>
            <Link href="/provider" className="btn-ghost btn-sm hidden sm:inline-flex">
              Provider portal
            </Link>
          </div>
        </div>
      </header>

      <main className="container-page w-full flex-1 py-8">
        <div className="animate-rise max-w-3xl space-y-2">
          <p className="eyebrow">Interactive demo</p>
          <h1 className="tw-title">
            Try ONECALL <span className="hero-accent">without a phone call</span>
          </h1>
          <p className="muted">
            {meta?.notice ??
              "Demo Mode drives the real ONECALL backend with synthetic calls: no real phone call is placed, SMS are recorded as simulated, and live call handoffs are suppressed."}
          </p>
        </div>

        {disabled ? (
          <div className="card card-pad mt-8 max-w-2xl space-y-3">
            <span className="grid h-11 w-11 place-items-center rounded-xl border border-warn-400/30 bg-warn-400/10 text-warn-300">
              <AlertIcon />
            </span>
            <h2 className="text-lg font-semibold text-mist-50">Demo Mode is disabled on this server</h2>
            <p className="muted">
              Set <code className="font-mono text-xs text-mist-200">DEMO_MODE=true</code> in the backend
              environment (it is the default) and restart the API to enable the guided scenarios and the
              in-browser call simulator.
            </p>
            <button type="button" className="btn-ghost btn-sm self-start" onClick={() => void loadCatalogue()}>
              <RefreshIcon className="h-4 w-4" />
              Check again
            </button>
          </div>
        ) : null}

        {!disabled && loadError && !meta ? (
          <div className="card card-pad mt-8 max-w-2xl space-y-3">
            <h2 className="text-lg font-semibold text-mist-50">Could not load Demo Mode</h2>
            <p className="muted">{loadError}</p>
            <button type="button" className="btn-ghost btn-sm self-start" onClick={() => void loadCatalogue()}>
              <RefreshIcon className="h-4 w-4" />
              Retry
            </button>
          </div>
        ) : null}

        {!disabled && !meta && !loadError ? (
          <div className="card card-pad mt-8 max-w-2xl">
            <p className="muted">Loading Demo Mode…</p>
          </div>
        ) : null}

        {meta && !disabled ? (
          <div className="mt-8 grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)] xl:grid-cols-[300px_minmax(0,1fr)_320px]">
            {/* Guided scenarios */}
            <section className="card h-fit overflow-hidden" aria-labelledby="scenarios-heading">
              <div className="border-b border-white/10 px-5 py-4">
                <h2 id="scenarios-heading" className="text-sm font-semibold text-mist-50">
                  Guided scenarios
                </h2>
                <p className="mt-1 text-xs leading-relaxed text-mist-500">
                  One click runs the whole call server-side against the real backend and shows the result.
                </p>
              </div>
              <ul className="divide-y divide-white/[0.06]">
                {meta.scenarios.map((scenario) => {
                  const running = busy === `run:${scenario.id}`;
                  return (
                    <li key={scenario.id} className="px-5 py-3.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="chip">{scenario.tag}</span>
                        <button
                          type="button"
                          className="btn-ghost btn-sm"
                          disabled={busy !== null}
                          onClick={() => void runScenario(scenario)}
                        >
                          {running ? "Running…" : "Run"}
                        </button>
                      </div>
                      <p className="mt-2 text-sm font-semibold text-mist-50">{scenario.title}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-mist-500">{scenario.blurb}</p>
                    </li>
                  );
                })}
              </ul>
            </section>

            {/* Phone simulator */}
            <section className="card flex min-h-[600px] flex-col overflow-hidden" aria-labelledby="simulator-heading">
              <div className="flex items-center justify-between gap-3 border-b border-white/10 px-5 py-3.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[#f22f46] text-[#ffffff]">
                    <PhoneIcon className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p id="simulator-heading" className="text-sm font-semibold text-mist-50">
                      ONECALL · demo call
                    </p>
                    <p className="truncate text-[11px] text-mist-500">
                      {sessionId
                        ? `Caller ${phoneMasked || "demo line"}${activeTitle ? ` · ${activeTitle}` : " · interactive"}`
                        : "No active call"}
                    </p>
                  </div>
                </div>
                {sessionId && !ended ? (
                  <span className="chip shrink-0 border-signal-400/30 text-signal-200">
                    <span className="h-1.5 w-1.5 animate-dot rounded-full bg-signal-400" aria-hidden="true" />
                    On call
                  </span>
                ) : (
                  <span className="chip shrink-0">Idle</span>
                )}
              </div>

              <div className="flex-1 space-y-3 overflow-y-auto bg-ink-950/60 p-5" aria-live="polite">
                {bubbles.length === 0 && busy === null ? (
                  <div className="flex h-full min-h-[320px] flex-col items-center justify-center gap-4 text-center">
                    <span className="grid h-12 w-12 place-items-center rounded-2xl border border-signal-400/25 bg-signal-400/10 text-signal-300">
                      <PhoneIcon className="h-5 w-5" />
                    </span>
                    <div className="max-w-xs space-y-1.5">
                      <p className="text-sm font-semibold text-mist-50">Start a demo call</p>
                      <p className="text-xs leading-relaxed text-mist-500">
                        Type as the caller and ONECALL answers through the real orchestrator and tools. Or
                        run a guided scenario on the left.
                      </p>
                    </div>
                    <button type="button" className="btn-primary" onClick={() => void startCall()} disabled={busy !== null}>
                      {busy === "start" ? "Connecting…" : "Start demo call"}
                      <ArrowRightIcon className="h-4 w-4" />
                    </button>
                  </div>
                ) : (
                  bubbles.map((bubble, index) => <DemoBubble key={`${index}-${bubble.role}`} bubble={bubble} />)
                )}
                {busy === "send" || busy === "start" ? (
                  <p className="text-center text-xs text-mist-500">ONECALL is thinking…</p>
                ) : null}
              </div>

              {summary?.pending_offer && !ended ? (
                <div className="border-t border-warn-400/30 bg-warn-400/[0.08] px-5 py-4">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-warn-300">
                    Provider offer waiting
                  </p>
                  <p className="mt-1 text-sm text-mist-100">
                    <strong className="font-semibold">{summary.pending_offer.provider_name}</strong> ·{" "}
                    {summary.pending_offer.amount_display} · ETA ~{summary.pending_offer.eta_minutes} min
                  </p>
                  <p className="mt-1 text-xs text-mist-500">
                    Act as the provider — this writes a real acceptance or decline event to the database.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      className="btn-primary btn-sm"
                      disabled={busy !== null}
                      onClick={() => void providerAction("accept")}
                    >
                      {busy === "accept" ? "Accepting…" : "Provider accepts"}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      disabled={busy !== null}
                      onClick={() => void providerAction("decline")}
                    >
                      {busy === "decline" ? "Declining…" : "Provider declines"}
                    </button>
                  </div>
                </div>
              ) : null}

              <form onSubmit={handleSubmit} className="border-t border-white/10 px-5 py-3.5">
                {sessionId && !ended ? (
                  <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex gap-1" role="group" aria-label="Message type">
                      <button
                        type="button"
                        className={composerMode === "say" ? "btn-primary btn-sm" : "btn-ghost btn-sm"}
                        aria-pressed={composerMode === "say"}
                        disabled={busy !== null}
                        onClick={() => setComposerMode("say")}
                      >
                        Talk on call
                      </button>
                      <button
                        type="button"
                        className={composerMode === "text" ? "btn-primary btn-sm" : "btn-ghost btn-sm"}
                        aria-pressed={composerMode === "text"}
                        disabled={busy !== null}
                        onClick={() => setComposerMode("text")}
                      >
                        Text ONECALL
                      </button>
                    </div>
                    <span className="text-[11px] text-mist-500">
                      {composerMode === "text"
                        ? "Simulates an SMS to ONECALL during the call (no real SMS)."
                        : "Speak as the caller on the call."}
                    </span>
                  </div>
                ) : null}
                {composerMode === "say" && canType && bubbles.length > 0 ? (
                  <div className="mb-2.5 flex flex-wrap gap-1.5">
                    {QUICK_LINES.map((line) => (
                      <button
                        key={line}
                        type="button"
                        className="chip transition-colors hover:border-signal-400/40 hover:text-signal-200"
                        onClick={() => void sendMessage(line)}
                        disabled={busy !== null}
                      >
                        {line}
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="flex gap-2">
                  <label className="sr-only" htmlFor="demo-message">
                    {composerMode === "text" ? "Text ONECALL" : "Speak as the caller"}
                  </label>
                  <input
                    id="demo-message"
                    className={composerMode === "text" ? "field font-mono text-[13px]" : "field"}
                    placeholder={
                      !sessionId
                        ? "Start a demo call first, or run a scenario…"
                        : ended
                          ? "This call has ended — start a new call or run a scenario."
                          : composerMode === "text"
                            ? "Type an SMS to ONECALL mid-call (e.g. a full address)…"
                            : "Type what you would say on the phone…"
                    }
                    value={input}
                    onChange={(event) => setInput(event.target.value)}
                    disabled={!sessionId || ended || busy !== null}
                    maxLength={composerMode === "text" ? 1600 : 1000}
                    autoComplete="off"
                  />
                  <button
                    type="submit"
                    className="btn-primary shrink-0"
                    disabled={!sessionId || ended || busy !== null || !input.trim()}
                  >
                    {busy === "text" ? "Texting…" : busy === "send" ? "Sending…" : composerMode === "text" ? "Text" : "Send"}
                  </button>
                </div>
                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex gap-2">
                    <button type="button" className="btn-ghost btn-sm" onClick={() => void startCall()} disabled={busy !== null}>
                      New call
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      onClick={() => void endCall()}
                      disabled={!sessionId || ended || busy !== null}
                    >
                      {busy === "end" ? "Ending…" : "End call"}
                    </button>
                  </div>
                  <span className="text-[11px] text-mist-500">No real call or SMS is sent in Demo Mode.</span>
                </div>
                {error ? (
                  <p role="alert" className="mt-2.5 rounded-lg border border-alert-400/40 bg-alert-500/10 px-3 py-2 text-xs text-alert-300">
                    {error}
                  </p>
                ) : null}
              </form>
            </section>

            {/* Live backend state */}
            <div className="space-y-4 lg:col-span-2 xl:col-span-1">
              <section className="card card-pad space-y-3" aria-labelledby="demo-state-heading">
                <h2 id="demo-state-heading" className="text-sm font-semibold text-mist-50">
                  Live backend state
                </h2>
                {!summary ? (
                  <p className="text-sm leading-relaxed text-mist-500">
                    Start a call or run a scenario to see the booking, incident and notifications that
                    ONECALL writes to its database.
                  </p>
                ) : (
                  <>
                    {summary.booking ? (
                      <div className="space-y-2 rounded-xl border border-white/10 bg-ink-850/60 p-4">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">
                            Booking
                          </span>
                          <StatusBadge status={summary.booking.status} label={summary.booking.status_label} />
                        </div>
                        <p className="font-mono text-xs text-mist-400">{summary.booking.reference}</p>
                        <p className="text-sm font-semibold text-mist-50">
                          {summary.booking.provider?.business_name ?? "Awaiting provider"}
                        </p>
                        <p className="text-xs text-mist-400">
                          {summary.booking.amount_display}
                          {summary.booking.eta_minutes ? ` · ETA ~${summary.booking.eta_minutes} min` : ""}
                        </p>
                        <div className="flex flex-wrap gap-2 pt-1">
                          <Link href={`/track/${summary.booking.id}`} className="btn-ghost btn-sm">
                            Caller tracking page
                          </Link>
                          <Link href="/ops" className="btn-ghost btn-sm">
                            See it in /ops
                          </Link>
                        </div>
                      </div>
                    ) : null}

                    {summary.incident ? (
                      <div className="space-y-1.5 rounded-xl border border-alert-400/30 bg-alert-500/[0.06] p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-alert-300">
                            Incident
                          </span>
                          <span className="chip border-alert-400/40 bg-alert-500/10 text-alert-300">
                            {summary.incident.simulation_label}
                          </span>
                        </div>
                        <p className="text-sm font-semibold text-mist-50">
                          {titleCase(summary.incident.kind)} emergency
                        </p>
                        <p className="text-xs text-mist-400">
                          {summary.incident.location_text || "Location pending"} ·{" "}
                          {titleCase(summary.incident.status)}
                        </p>
                        {summary.incident.guidance.length ? (
                          <p className="text-xs leading-relaxed text-mist-500">
                            Guidance given: {summary.incident.guidance[0]}
                          </p>
                        ) : null}
                        <Link href="/ops" className="btn-ghost btn-sm mt-1">
                          Open operations dashboard
                        </Link>
                      </div>
                    ) : null}

                    {summary.suppressed_handoff ? (
                      <div className="rounded-xl border border-warn-400/30 bg-warn-400/[0.08] p-3.5 text-xs leading-relaxed text-warn-300">
                        Demo safety: ONECALL requested a live{" "}
                        {String(summary.suppressed_handoff.mode || "connection")} handoff, but Demo Mode
                        suppressed it — no real call was placed.
                      </div>
                    ) : null}

                    {summary.route ? (
                      <div className="space-y-1 rounded-xl border border-white/10 bg-ink-850/60 p-4">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">
                          Call route
                        </p>
                        <p className="text-sm font-semibold text-mist-50">{summary.route.label}</p>
                        <p className="text-xs text-mist-400">{summary.route.status_label}</p>
                      </div>
                    ) : null}

                    {summary.inbound_sms?.length ? (
                      <div className="space-y-2">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">
                          Texts sent during the call
                        </p>
                        {summary.inbound_sms.slice(0, 2).map((sms) => (
                          <div key={sms.id} className="rounded-xl border border-white/10 bg-ink-850/60 p-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="chip">SMS from caller · simulated</span>
                              {sms.linked_to_call ? (
                                <span className="chip border-signal-400/30 text-signal-200">linked to call</span>
                              ) : null}
                            </div>
                            <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-mist-400">
                              {sms.body}
                            </p>
                          </div>
                        ))}
                      </div>
                    ) : null}

                    <div className="space-y-2">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">
                        Notifications
                      </p>
                      {summary.notifications.length === 0 ? (
                        <p className="text-xs text-mist-500">No notifications yet.</p>
                      ) : (
                        summary.notifications.slice(0, 2).map((notification) => (
                          <div key={notification.id} className="rounded-xl border border-white/10 bg-ink-850/60 p-3">
                            <div className="flex items-center justify-between gap-2">
                              <span className="chip">
                                SMS · {notification.status === "simulated" ? "simulated in demo" : notification.status}
                              </span>
                              <span className="text-[11px] text-mist-500">
                                {formatDateTime(notification.created_at)}
                              </span>
                            </div>
                            <p className="mt-1.5 line-clamp-4 text-xs leading-relaxed text-mist-400">
                              {notification.body}
                            </p>
                          </div>
                        ))
                      )}
                    </div>

                    {!summary.booking &&
                    !summary.incident &&
                    !summary.route &&
                    summary.notifications.length === 0 &&
                    (summary.inbound_sms?.length ?? 0) === 0 &&
                    !summary.suppressed_handoff ? (
                      <p className="text-xs text-mist-500">
                        Nothing booked yet — keep talking to the agent.
                      </p>
                    ) : null}
                  </>
                )}
              </section>

              <section className="card card-pad space-y-2">
                <h2 className="text-sm font-semibold text-mist-50">What is real here?</h2>
                <ul className="space-y-1.5 text-xs leading-relaxed text-mist-500">
                  <li>· Every reply comes from the same orchestrator, tools and database as live Twilio calls.</li>
                  <li>· Provider accept/decline uses the real booking engine and appears in the provider portal and operations dashboard.</li>
                  <li>· Caller texts are stored as inbound SMS linked to the call (simulated — no real SMS is sent or received).</li>
                  <li>· Government guides come from curated stored content and always point to the official portal; no fees or timelines are invented.</li>
                  <li>· Calls are synthetic (+1 555 01xx fictional numbers), SMS are recorded as simulated, and live handoffs are suppressed.</li>
                </ul>
              </section>
            </div>
          </div>
        ) : null}
      </main>
      <SiteFooter />
    </div>
  );
}

function DemoBubble({ bubble }: { bubble: Bubble }) {
  if (bubble.role === "system") {
    return <p className="py-1 text-center text-[11px] font-medium text-mist-500">{bubble.text}</p>;
  }
  if (bubble.role === "provider") {
    return (
      <div className="mx-auto max-w-[92%] rounded-xl border border-warn-400/30 bg-warn-400/[0.08] px-3.5 py-2.5 text-xs leading-relaxed text-warn-300">
        <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.14em]">
          Provider · demo action
        </span>
        {bubble.text}
      </div>
    );
  }
  const isCaller = bubble.role === "caller" || bubble.role === "caller_sms";
  const isText = bubble.role === "caller_sms";
  return (
    <div className={`flex ${isCaller ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
          isCaller
            ? `rounded-br-md border bg-ink-800 text-mist-100 ${isText ? "border-dashed border-signal-400/35" : "border-white/10"}`
            : "rounded-bl-md border border-signal-400/25 bg-signal-400/[0.08] text-mist-100"
        }`}
      >
        <span
          className={`mb-1 block text-[10px] font-semibold uppercase tracking-[0.16em] ${
            isCaller ? "text-mist-500" : "text-signal-300"
          }`}
        >
          {isText ? "Caller · text message" : isCaller ? "Caller" : "ONECALL"}
        </span>
        {bubble.text}
      </div>
    </div>
  );
}
