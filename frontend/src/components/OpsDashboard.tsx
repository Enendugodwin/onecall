"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Brand } from "@/components/Brand";
import { LoginForm } from "@/components/LoginForm";
import { ServiceIcon } from "@/components/ServiceIcon";
import { StatusBadge } from "@/components/StatusBadge";
import { Timeline } from "@/components/Timeline";
import {
  ActivityIcon,
  AlertIcon,
  BookIcon,
  HomeIcon,
  LogOutIcon,
  PhoneIcon,
  RefreshIcon,
  ShieldIcon,
  UsersIcon,
} from "@/components/icons";
import { api } from "@/lib/api";
import { cap, formatDateTime, formatTime, humanizeEvent, money, timeAgo, titleCase } from "@/lib/format";
import { useLiveEvents, usePolling, useStoredSession } from "@/lib/hooks";
import type { StoredSession } from "@/lib/hooks";
import type {
  AuditDto,
  BookingDto,
  CallDto,
  CallRouteDto,
  DirectoryContactDto,
  DispatchEventDto,
  HealthInfo,
  IncidentDto,
  KnowledgeEntryDto,
  OfferDto,
  OverviewDto,
  ProviderDto,
  UserInfo,
} from "@/lib/types";

type Tab = "overview" | "dispatch" | "emergencies" | "providers" | "directory" | "audit";

interface OpsSnapshot {
  overview: OverviewDto;
  bookings: BookingDto[];
  incidents: IncidentDto[];
  providers: ProviderDto[];
  audit: AuditDto[];
  events: DispatchEventDto[];
  calls: CallDto[];
  directory: DirectoryContactDto[];
  routes: CallRouteDto[];
  knowledge: KnowledgeEntryDto[];
  health: HealthInfo | null;
}

async function loadSnapshot(token: string): Promise<OpsSnapshot> {
  const [overview, bookings, incidents, providers, audit, events, calls, directory, routes, knowledge, health] =
    await Promise.all([
      api<OverviewDto>("/api/ops/overview", { token }),
      api<{ bookings: BookingDto[] }>("/api/ops/bookings?limit=100", { token }),
      api<{ incidents: IncidentDto[] }>("/api/ops/incidents?limit=100", { token }),
      api<{ providers: ProviderDto[] }>("/api/ops/providers", { token }),
      api<{ events: AuditDto[] }>("/api/ops/audit?limit=100", { token }),
      api<{ events: DispatchEventDto[] }>("/api/ops/events?limit=100", { token }),
      api<{ calls: CallDto[] }>("/api/ops/calls?limit=50", { token }),
      api<{ contacts: DirectoryContactDto[] }>("/api/ops/directory", { token }),
      api<{ routes: CallRouteDto[] }>("/api/ops/routes?limit=100", { token }),
      api<{ entries: KnowledgeEntryDto[] }>("/api/ops/knowledge", { token }),
      api<HealthInfo>("/api/health").catch(() => null),
    ]);
  return {
    overview,
    bookings: bookings.bookings,
    incidents: incidents.incidents,
    providers: providers.providers,
    audit: audit.events,
    events: events.events,
    calls: calls.calls,
    directory: directory.contacts,
    routes: routes.routes,
    knowledge: knowledge.entries,
    health,
  };
}

const AUTH_ERROR_PATTERN = /token|not authenticated|not found or inactive/i;

export function OpsDashboard() {
  const { session, ready, save, clear } = useStoredSession<UserInfo>("onecall_ops_session");

  if (!ready) {
    return (
      <OpsFrame>
        <div className="card card-pad">
          <p className="muted">Loading operations dashboard…</p>
        </div>
      </OpsFrame>
    );
  }

  if (!session) {
    return (
      <OpsFrame>
        <LoginForm
          title="Operations dashboard"
          subtitle="Sign in to monitor live calls, dispatch, emergency incidents and the audit trail."
          onSubmit={async (email, password) => {
            const result = await api<{ access_token: string; user: UserInfo }>("/api/auth/login", {
              method: "POST",
              body: { email, password },
            });
            if (result.user.role !== "operations" && result.user.role !== "admin") {
              throw new Error("This account does not have operations access.");
            }
            save({ token: result.access_token, user: result.user });
          }}
          demoHint={
            <>
              <span className="font-medium text-mist-300">Demo operations accounts</span> — password{" "}
              <code className="font-mono text-mist-200">OneCall-Demo-2027!</code> unless you changed{" "}
              <code className="font-mono">DEMO_PASSWORD</code>:
              <br />
              <code className="font-mono text-mist-300">ops@onecall.demo</code> · operations role
              <br />
              <code className="font-mono text-mist-300">admin@onecall.demo</code> · admin role
            </>
          }
        />
      </OpsFrame>
    );
  }

  return <OpsWorkspace session={session} onSignOut={clear} />;
}

function OpsFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="tw-topbar">
        <div className="container-page flex h-16 items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Brand />
            <span className="chip hidden sm:inline-flex">Operations console</span>
          </div>
          <div className="flex items-center gap-2">
            <Link href="/" className="btn-ghost btn-sm">
              Home
            </Link>
            <Link href="/provider" className="btn-ghost btn-sm">
              Provider portal
            </Link>
          </div>
        </div>
      </header>
      <main className="container-page flex flex-1 items-start justify-center py-14 sm:py-20">{children}</main>
    </div>
  );
}

const TAB_META: Record<Tab, { title: string; blurb: string }> = {
  overview: { title: "Overview", blurb: "Live pulse of calls, bookings, offers and incidents across ONECALL." },
  dispatch: { title: "Dispatch", blurb: "Every service request, its provider offers and the immutable dispatch timeline." },
  emergencies: { title: "Emergencies", blurb: "High-priority incidents, guidance given and live-connection status." },
  providers: { title: "Providers", blurb: "Demo provider directory, verification state and availability." },
  directory: { title: "Directory", blurb: "Call routing history, contact directory and the SMS information library." },
  audit: { title: "Audit", blurb: "Who did what, when — logins, approvals, cancellations and configuration changes." },
};

function RailIcon({ id }: { id: Tab }) {
  switch (id) {
    case "overview":
      return <ActivityIcon className="h-5 w-5" />;
    case "dispatch":
      return <PhoneIcon className="h-5 w-5" />;
    case "emergencies":
      return <AlertIcon className="h-5 w-5" />;
    case "providers":
      return <UsersIcon className="h-5 w-5" />;
    case "directory":
      return <BookIcon className="h-5 w-5" />;
    default:
      return <ShieldIcon className="h-5 w-5" />;
  }
}

function OpsWorkspace({
  session,
  onSignOut,
}: {
  session: StoredSession<UserInfo>;
  onSignOut: () => void;
}) {
  const token = session.token;
  const [tab, setTab] = useState<Tab>("overview");
  const [selectedBookingId, setSelectedBookingId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<BookingDto | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const snapshot = usePolling<OpsSnapshot>(() => loadSnapshot(token), 5000);
  const refreshSnapshot = snapshot.refresh;
  const live = useLiveEvents(
    token,
    useCallback(() => {
      void refreshSnapshot();
    }, [refreshSnapshot]),
  );

  useEffect(() => {
    if (snapshot.error && AUTH_ERROR_PATTERN.test(snapshot.error)) onSignOut();
  }, [snapshot.error, onSignOut]);

  const snapshotData = snapshot.data;
  useEffect(() => {
    if (!selectedBookingId) {
      setSelectedDetail(null);
      return;
    }
    let cancelled = false;
    api<BookingDto>(`/api/ops/bookings/${selectedBookingId}`, { token })
      .then((detail) => {
        if (!cancelled) setSelectedDetail(detail);
      })
      .catch(() => {
        /* the next poll will surface any persistent error */
      });
    return () => {
      cancelled = true;
    };
  }, [selectedBookingId, token, snapshotData]);

  const runAction = useCallback(
    async (key: string, action: () => Promise<unknown>) => {
      setBusyKey(key);
      setActionError(null);
      try {
        await action();
      } catch (err) {
        setActionError(err instanceof Error ? err.message : "Action failed. Please try again.");
      } finally {
        setBusyKey(null);
        await refreshSnapshot();
      }
    },
    [refreshSnapshot],
  );

  const data = snapshotData;
  const overview = data?.overview;
  const openIncidents = data?.incidents.filter((incident) => incident.status !== "closed").length ?? 0;

  const tabs: { id: Tab; label: string; badge?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "dispatch", label: "Dispatch", badge: overview?.active_bookings },
    { id: "emergencies", label: "Emergencies", badge: openIncidents },
    { id: "providers", label: "Providers" },
    { id: "directory", label: "Directory" },
    { id: "audit", label: "Audit" },
  ];

  return (
    <div className="flex min-h-screen">
      {/* Twilio-Console-style slim icon rail */}
      <aside className="tw-rail" aria-label="Console navigation">
        <Link
          href="/"
          aria-label="ONECALL home"
          className="mb-5 grid h-10 w-10 place-items-center rounded-full bg-[#f22f46] text-[#ffffff] shadow-[0_8px_18px_-8px_rgba(242,47,70,0.65)]"
        >
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21 16.5v2.8a1.8 1.8 0 0 1-2 1.8 18 18 0 0 1-7.8-2.8 17.6 17.6 0 0 1-5.4-5.4A18 18 0 0 1 3 5a1.8 1.8 0 0 1 1.8-2h2.8a1.8 1.8 0 0 1 1.8 1.6c.1.9.3 1.7.6 2.5a1.8 1.8 0 0 1-.4 1.9L8.6 10a14.4 14.4 0 0 0 5.4 5.4l1-1a1.8 1.8 0 0 1 1.9-.4c.8.3 1.6.5 2.5.6a1.8 1.8 0 0 1 1.6 1.9z" />
          </svg>
        </Link>
        <div role="tablist" aria-label="Dashboard sections" aria-orientation="vertical" className="flex flex-col items-center gap-1.5">
          {tabs.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                aria-label={item.label}
                title={item.label}
                onClick={() => setTab(item.id)}
                className="tw-rail-btn"
              >
                <RailIcon id={item.id} />
                {item.badge ? (
                  <span className={`tw-rail-badge ${item.id === "emergencies" ? "" : "!bg-[#2563eb]"}`}>{item.badge}</span>
                ) : null}
              </button>
            );
          })}
        </div>
        <div className="mt-auto flex flex-col items-center gap-1.5">
          <Link href="/provider" className="tw-rail-btn" aria-label="Provider portal" title="Provider portal">
            <UsersIcon className="h-5 w-5" />
          </Link>
          <Link href="/" className="tw-rail-btn" aria-label="ONECALL home page" title="ONECALL home">
            <HomeIcon className="h-5 w-5" />
          </Link>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="tw-topbar">
          <div className="flex h-16 items-center justify-between gap-4 px-5 sm:px-8">
            <div className="flex min-w-0 items-center gap-3">
              <span className="md:hidden">
                <Brand withTagline={false} />
              </span>
              <div className="hidden min-w-0 items-center gap-2.5 md:flex">
                <span className="text-sm font-semibold text-mist-50">ONECALL Operations</span>
                <span className="chip">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${live ? "animate-dot bg-signal-400" : "bg-mist-500"}`}
                    aria-hidden="true"
                  />
                  {live ? "Live" : "Polling"}
                </span>
                <span className="hidden truncate text-xs text-mist-500 lg:block">
                  {session.user.email} · {session.user.role}
                </span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button className="btn-ghost btn-sm" onClick={onSignOut} type="button">
                <LogOutIcon className="h-4 w-4" />
                Sign out
              </button>
            </div>
          </div>
          {/* Compact tab strip for small screens; the icon rail replaces it on md+. */}
          <div className="flex gap-1 overflow-x-auto px-5 pb-2 md:hidden" role="tablist" aria-label="Dashboard sections (compact)">
            {tabs.map((item) => {
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setTab(item.id)}
                  className={`inline-flex shrink-0 items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors ${
                    active ? "bg-signal-400/10 text-signal-200" : "text-mist-400 hover:bg-ink-850 hover:text-mist-100"
                  }`}
                >
                  {item.label}
                  {item.badge ? (
                    <span
                      className={`tabular rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                        item.id === "emergencies" ? "bg-alert-500/15 text-alert-300" : "bg-ink-850 text-mist-300"
                      }`}
                    >
                      {item.badge}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </header>

        <main className="w-full max-w-[1320px] flex-1 space-y-6 px-5 py-7 sm:px-8 lg:px-10">
          <div className="animate-rise space-y-1.5">
            <p className="eyebrow">Operations console</p>
            <h1 className="tw-title">{TAB_META[tab].title}</h1>
            <p className="muted max-w-2xl">{TAB_META[tab].blurb}</p>
          </div>

          {actionError ? (
          <p role="alert" className="rounded-xl border border-alert-400/40 bg-alert-500/10 px-4 py-3 text-sm text-alert-300">
            {actionError}
          </p>
        ) : null}

        {snapshot.error && !data ? (
          <div className="card card-pad flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm font-medium text-mist-100">Could not load the dashboard</p>
              <p className="muted mt-0.5">{snapshot.error}</p>
            </div>
            <button className="btn-ghost btn-sm" onClick={() => void refreshSnapshot()} type="button">
              <RefreshIcon className="h-4 w-4" />
              Retry
            </button>
          </div>
        ) : null}

        {!data && !snapshot.error ? (
          <div className="card card-pad">
            <p className="muted">Loading live operational data…</p>
          </div>
        ) : null}

        {data && overview ? (
          <>
            {tab === "overview" ? <OverviewTab data={data} /> : null}
            {tab === "dispatch" ? (
              <DispatchTab
                bookings={data.bookings}
                selectedBookingId={selectedBookingId}
                onSelect={(id) => setSelectedBookingId((current) => (current === id ? null : id))}
                detail={selectedDetail ?? data.bookings.find((b) => b.id === selectedBookingId) ?? null}
                busyKey={busyKey}
                onCancel={(booking) =>
                  void runAction(`cancel-${booking.id}`, () =>
                    api(`/api/ops/bookings/${booking.id}/cancel`, {
                      method: "POST",
                      token,
                      body: { reason: "Cancelled by operator" },
                    }),
                  )
                }
              />
            ) : null}
            {tab === "emergencies" ? (
              <EmergenciesTab
                incidents={data.incidents}
                health={data.health}
                busyKey={busyKey}
                onAcknowledge={(incident) =>
                  void runAction(`ack-${incident.id}`, () =>
                    api(`/api/ops/incidents/${incident.id}/acknowledge`, { method: "POST", token }),
                  )
                }
                onClose={(incident) =>
                  void runAction(`close-${incident.id}`, () =>
                    api(`/api/ops/incidents/${incident.id}/close`, {
                      method: "POST",
                      token,
                      body: { note: "Closed from the operations dashboard" },
                    }),
                  )
                }
              />
            ) : null}
            {tab === "providers" ? (
              <ProvidersTab
                providers={data.providers}
                busyKey={busyKey}
                onSetVerification={(provider, status) =>
                  void runAction(`verify-${provider.id}`, () =>
                    api(`/api/ops/providers/${provider.id}/verification`, {
                      method: "POST",
                      token,
                      body: { status },
                    }),
                  )
                }
              />
            ) : null}
            {tab === "directory" ? (
              <DirectoryTab
                contacts={data.directory}
                routes={data.routes}
                knowledge={data.knowledge}
              />
            ) : null}
            {tab === "audit" ? <AuditTab audit={data.audit} /> : null}
          </>
        ) : null}

          <p className="text-xs leading-relaxed text-mist-500">
            Live data from the ONECALL backend (polling every 5 seconds, plus WebSocket push). Emergency
            escalation is simulated unless a live emergency destination is configured. Providers,
            prices, ETAs, directory numbers and recipes in this environment are demonstration data.
          </p>
        </main>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Overview                                                            */
/* ------------------------------------------------------------------ */
function OverviewTab({ data }: { data: OpsSnapshot }) {
  const { overview, events, calls, health } = data;
  const stats = [
    { label: "Active calls", value: overview.active_calls, hint: `${overview.total_calls} total calls`, tone: "default" as const },
    { label: "Active bookings", value: overview.active_bookings, hint: `${overview.completed_requests} completed`, tone: "signal" as const },
    {
      label: "Pending offers",
      value: overview.pending_offers,
      hint: "awaiting provider response",
      tone: overview.pending_offers > 0 ? ("warn" as const) : ("default" as const),
    },
    { label: "Accepted / in progress", value: overview.accepted_requests, hint: "provider confirmed", tone: "default" as const },
    {
      label: "Open incidents",
      value: overview.open_incidents,
      hint: "simulated escalation",
      tone: overview.open_incidents > 0 ? ("alert" as const) : ("default" as const),
    },
    {
      label: "Providers online",
      value: `${overview.providers_online}/${overview.providers_total}`,
      hint: "demo providers",
      tone: "default" as const,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        {stats.map((stat) => (
          <StatCard key={stat.label} {...stat} />
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="card overflow-hidden" aria-labelledby="live-calls-heading">
          <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
            <h2 id="live-calls-heading" className="flex items-center gap-2 text-sm font-semibold text-mist-100">
              <PhoneIcon className="h-4 w-4 text-signal-300" />
              Live &amp; recent calls
            </h2>
            <span className="text-xs text-mist-500">{calls.length} shown</span>
          </div>
          {calls.length === 0 ? (
            <p className="muted card-pad">No calls yet. Dial the ONECALL number or run the demo script to start a call.</p>
          ) : (
            <ul className="max-h-[420px] divide-y divide-white/[0.06] overflow-y-auto">
              {calls.slice(0, 12).map((call) => (
                <li key={call.id} className="flex items-center justify-between gap-3 px-5 py-3.5">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-white/10 bg-white/[0.03] text-mist-300">
                      <PhoneIcon className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <p className="font-mono text-sm text-mist-100">{call.from_masked || "Unknown caller"}</p>
                      <p className="truncate text-xs text-mist-500">
                        {call.summary.service_type
                          ? titleCase(call.summary.service_type)
                          : call.summary.flow
                            ? titleCase(call.summary.flow)
                            : "No request yet"}
                        {call.summary.demo ? " · Demo Mode" : ""}{" "}
                        · {formatTime(call.started_at)}
                        {call.ended_at ? ` – ${formatTime(call.ended_at)}` : ""}
                      </p>
                    </div>
                  </div>
                  <span
                    className={`chip shrink-0 ${
                      call.status === "in_progress" ? "border-signal-400/30 text-signal-200" : ""
                    }`}
                  >
                    {call.status === "in_progress" ? "On call" : call.status === "completed" ? "Ended" : titleCase(call.status)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card overflow-hidden" aria-labelledby="activity-heading">
          <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
            <h2 id="activity-heading" className="text-sm font-semibold text-mist-100">
              Recent dispatch activity
            </h2>
            <span className="text-xs text-mist-500">immutable event log</span>
          </div>
          {events.length === 0 ? (
            <p className="muted card-pad">Dispatch events will appear here as requests move through the lifecycle.</p>
          ) : (
            <ul className="max-h-[420px] divide-y divide-white/[0.06] overflow-y-auto">
              {events.slice(0, 14).map((event) => (
                <li key={event.id} className="flex items-start justify-between gap-3 px-5 py-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-mist-100">{humanizeEvent(event.event_type)}</p>
                    {event.message ? <p className="mt-0.5 line-clamp-2 text-xs text-mist-500">{event.message}</p> : null}
                  </div>
                  <time className="tabular shrink-0 text-xs text-mist-500" dateTime={event.created_at}>
                    {timeAgo(event.created_at)}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {health ? (
        <div className="flex flex-wrap gap-2 text-[11px] text-mist-500">
          <span className="chip">AI engine: {health.llm_mode === "scripted" ? "local scripted adapter" : "hosted LLM"}</span>
          <span className="chip">Notifications: {health.notifications_mode}</span>
          <span className="chip">Provider search: {health.provider_search}</span>
          <span className="chip">
            Twilio signatures: {health.signature_validation ? "validated" : "not validated (dev)"}
          </span>
          <span className="chip">Emergency mode: {health.emergency_mode}</span>
          <span className="chip">Call routing: {health.call_routing_mode}</span>
        </div>
      ) : null}
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: string | number;
  hint?: string;
  tone: "default" | "warn" | "alert" | "signal";
}) {
  const toneClass =
    tone === "alert"
      ? "border-alert-400/35 bg-alert-500/[0.07]"
      : tone === "warn"
        ? "border-warn-400/25"
        : tone === "signal"
          ? "border-signal-400/25"
          : "border-white/10";
  const valueClass = tone === "alert" ? "text-alert-300" : tone === "warn" ? "text-warn-300" : "text-mist-50";
  return (
    <div className={`rounded-2xl border bg-ink-900 p-4 shadow-[0_1px_2px_rgba(16,24,40,0.04)] ${toneClass}`}>
      <p className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">{label}</p>
      <p className={`tabular mt-2 text-[28px] font-bold leading-none tracking-tight ${valueClass}`}>{value}</p>
      {hint ? <p className="mt-2 text-xs text-mist-500">{hint}</p> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Dispatch                                                            */
/* ------------------------------------------------------------------ */
function DispatchTab({
  bookings,
  selectedBookingId,
  detail,
  busyKey,
  onSelect,
  onCancel,
}: {
  bookings: BookingDto[];
  selectedBookingId: string | null;
  detail: BookingDto | null;
  busyKey: string | null;
  onSelect: (id: string) => void;
  onCancel: (booking: BookingDto) => void;
}) {
  return (
    <div className={`grid gap-4 ${selectedBookingId ? "lg:grid-cols-[0.95fr_1.05fr]" : ""}`}>
      <section className="card overflow-hidden" aria-labelledby="requests-heading">
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
          <h2 id="requests-heading" className="text-sm font-semibold text-mist-100">
            Service requests
          </h2>
          <span className="text-xs text-mist-500">{bookings.length} total</span>
        </div>
        {bookings.length === 0 ? (
          <p className="muted card-pad">
            No service requests yet. Make a test call or run the demo script — new bookings appear here
            live.
          </p>
        ) : (
          <ul className="max-h-[640px] divide-y divide-white/[0.06] overflow-y-auto">
            {bookings.map((booking) => {
              const selected = booking.id === selectedBookingId;
              return (
                <li key={booking.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(booking.id)}
                    aria-pressed={selected}
                    className={`w-full px-5 py-3.5 text-left transition-colors hover:bg-white/[0.03] ${
                      selected ? "bg-signal-400/[0.07]" : ""
                    }`}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-mono text-xs text-mist-400">{booking.reference}</span>
                      <StatusBadge status={booking.status} label={booking.status_label} />
                    </div>
                    <p className="mt-1.5 text-sm font-medium text-mist-100">
                      {cap(booking.service_label)} · {booking.provider?.business_name ?? "No provider yet"}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-mist-500">
                      {booking.location_text || "No location"} · {booking.caller.phone_masked || "unknown caller"} ·{" "}
                      {booking.amount_display} · {timeAgo(booking.created_at)}
                    </p>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {selectedBookingId ? (
        <BookingDetail
          booking={detail}
          busyKey={busyKey}
          onCancel={onCancel}
        />
      ) : null}
    </div>
  );
}

function BookingDetail({
  booking,
  busyKey,
  onCancel,
}: {
  booking: BookingDto | null;
  busyKey: string | null;
  onCancel: (booking: BookingDto) => void;
}) {
  if (!booking) {
    return (
      <section className="card card-pad">
        <p className="muted">Loading booking detail…</p>
      </section>
    );
  }
  const cancelling = busyKey === `cancel-${booking.id}`;
  const offers: OfferDto[] = booking.offers ?? [];
  return (
    <section className="card card-pad space-y-5" aria-label={`Booking ${booking.reference} detail`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="font-mono text-xs text-mist-400">{booking.reference}</p>
          <h2 className="text-lg font-semibold tracking-tight text-mist-50">
            {cap(booking.service_label)}
          </h2>
          <p className="text-xs text-mist-500">
            Created {formatDateTime(booking.created_at)} · updated {timeAgo(booking.updated_at)}
          </p>
        </div>
        <StatusBadge status={booking.status} label={booking.status_label} />
      </div>

      {booking.description ? (
        <p className="rounded-xl border border-white/[0.07] bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-mist-200">
          “{booking.description}”
        </p>
      ) : null}

      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-3">
        <Field label="Caller" value={booking.caller.phone_masked || "—"} mono />
        <Field label="Location" value={booking.location_text || "—"} />
        <Field label="Provider" value={booking.provider?.business_name ?? "Not assigned yet"} />
        <Field label="Quote" value={`${booking.amount_display} (demo)`} />
        <Field label="ETA" value={booking.eta_minutes ? `${booking.eta_minutes} min` : "—"} />
        <Field label="Accepted" value={booking.accepted_at ? formatDateTime(booking.accepted_at) : "—"} />
      </dl>

      {offers.length > 0 ? (
        <div className="space-y-2 border-t border-white/[0.07] pt-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-mist-400">Provider offers</h3>
          <ul className="space-y-2">
            {offers.map((offer) => (
              <li
                key={offer.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-2.5 text-sm"
              >
                <span className="font-medium text-mist-100">
                  <span className="tabular mr-2 text-xs text-mist-500">#{offer.sequence}</span>
                  {offer.provider_name}
                </span>
                <span className="flex items-center gap-2 text-xs text-mist-400">
                  <span className="tabular">{offer.amount_display}</span>
                  <StatusBadge status={offer.status} label={titleCase(offer.status)} />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="space-y-3 border-t border-white/[0.07] pt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-mist-400">Dispatch timeline</h3>
        <Timeline events={booking.events ?? []} />
      </div>

      {booking.is_active ? (
        <div className="flex items-center justify-between gap-3 border-t border-white/[0.07] pt-4">
          <p className="text-xs text-mist-500">Cancelling records an event and notifies the caller.</p>
          <button className="btn-danger btn-sm" type="button" disabled={cancelling} onClick={() => onCancel(booking)}>
            {cancelling ? "Cancelling…" : "Cancel booking"}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function Field({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">{label}</dt>
      <dd className={`mt-0.5 break-words text-mist-100 ${mono ? "font-mono text-xs" : ""}`}>{value}</dd>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Emergencies                                                         */
/* ------------------------------------------------------------------ */
function EmergenciesTab({
  incidents,
  health,
  busyKey,
  onAcknowledge,
  onClose,
}: {
  incidents: IncidentDto[];
  health: HealthInfo | null;
  busyKey: string | null;
  onAcknowledge: (incident: IncidentDto) => void;
  onClose: (incident: IncidentDto) => void;
}) {
  const liveMode = Boolean(health && health.emergency_connect_mode !== "simulated");
  const liveLabel = health?.emergency_destination_label || "the configured emergency destination";
  const liveMethod = health?.emergency_connect_mode === "bridge" ? "callback bridge" : "call transfer";
  return (
    <div className="space-y-5">
      {liveMode ? (
        <div className="flex items-start gap-3 rounded-2xl border border-alert-400/40 bg-alert-500/[0.09] px-4 py-3.5 text-sm leading-relaxed text-alert-200">
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            <strong className="font-semibold">Live emergency connection is enabled ({liveMethod}).</strong>{" "}
            For new emergency calls ONECALL can {health?.emergency_connect_mode === "bridge" ? "call" : "reroute the caller's call to"}{" "}
            {liveLabel} through Twilio, and the incident below records the real call status. Existing
            simulated incidents remain labelled as simulated.
          </p>
        </div>
      ) : (
        <div className="flex items-start gap-3 rounded-2xl border border-alert-400/30 bg-alert-500/[0.07] px-4 py-3.5 text-sm leading-relaxed text-alert-200">
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            <strong className="font-semibold">Simulated escalation only.</strong> ONECALL has not contacted
            any emergency service. Callers are advised to dial 112. Operators use this view to acknowledge
            and track incidents in the demo.
          </p>
        </div>
      )}

      {incidents.length === 0 ? (
        <div className="card card-pad">
          <p className="muted">
            No emergency incidents recorded. When a caller reports a life-threatening emergency, the
            incident appears here immediately with the guidance that was given.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-2">
          {incidents.map((incident) => {
            const ackBusy = busyKey === `ack-${incident.id}`;
            const closeBusy = busyKey === `close-${incident.id}`;
            return (
              <article
                key={incident.id}
                className={`card card-pad space-y-4 ${
                  incident.status === "open" ? "border-alert-400/40 bg-alert-500/[0.04]" : ""
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <p className="flex items-center gap-2 text-base font-semibold text-mist-50">
                      <AlertIcon className="h-4.5 w-4.5 text-alert-300" />
                      {titleCase(incident.kind)} emergency
                    </p>
                    <p className="text-xs text-mist-500">
                      Reported {formatDateTime(incident.created_at)} · {incident.caller_phone_masked || "unknown caller"}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={incident.status} label={titleCase(incident.status)} />
                    <span
                      className={`chip ${
                        incident.simulated
                          ? "border-alert-400/40 bg-alert-500/10 text-alert-300"
                          : "border-alert-400/60 bg-alert-500/20 text-alert-100"
                      }`}
                    >
                      {incident.simulation_label}
                    </span>
                  </div>
                </div>

                <p className="rounded-xl border border-white/[0.07] bg-ink-950/50 px-4 py-3 text-sm leading-relaxed text-mist-200">
                  “{incident.description}”
                </p>

                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <Field label="Location" value={incident.location_text || "Not captured yet"} />
                  <Field
                    label="Escalation"
                    value={
                      incident.acknowledged_by
                        ? `Acknowledged by ${incident.acknowledged_by}`
                        : titleCase(incident.escalation_status)
                    }
                  />
                </dl>

                {!incident.simulated ? (
                  <div className="rounded-xl border border-alert-400/25 bg-alert-500/[0.06] px-4 py-3 text-xs leading-relaxed text-mist-300">
                    <span className="font-semibold text-alert-200">{incident.connect_mode_label}</span> to{" "}
                    <span className="font-mono">{incident.connect_destination_masked || "destination"}</span> —{" "}
                    {incident.connect_status_label}
                    {incident.connected_at ? ` · responder answered ${formatDateTime(incident.connected_at)}` : ""}
                  </div>
                ) : null}

                {incident.guidance.length > 0 ? (
                  <div className="space-y-1.5">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-mist-500">
                      Approved guidance given to caller
                    </p>
                    <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-mist-300">
                      {incident.guidance.map((line, index) => (
                        <li key={index}>{line}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-end gap-2 border-t border-white/[0.07] pt-4">
                  {incident.status === "closed" ? (
                    <span className="text-xs text-mist-500">Closed {formatDateTime(incident.closed_at)}</span>
                  ) : (
                    <>
                      {incident.status === "open" ? (
                        <button
                          className="btn-primary btn-sm"
                          type="button"
                          disabled={ackBusy}
                          onClick={() => onAcknowledge(incident)}
                        >
                          {ackBusy ? "Acknowledging…" : "Acknowledge incident"}
                        </button>
                      ) : null}
                      <button
                        className="btn-ghost btn-sm"
                        type="button"
                        disabled={closeBusy}
                        onClick={() => onClose(incident)}
                      >
                        {closeBusy ? "Closing…" : "Close incident"}
                      </button>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Providers                                                           */
/* ------------------------------------------------------------------ */
function verificationClasses(status: string): string {
  if (status === "verified") return "border-signal-400/30 bg-signal-400/10 text-signal-200";
  if (status === "pending_verification") return "border-warn-400/35 bg-warn-400/10 text-warn-300";
  if (status === "suspended" || status === "rejected") return "border-alert-400/40 bg-alert-500/10 text-alert-300";
  return "border-white/10 bg-white/[0.04] text-mist-400";
}

function ProvidersTab({
  providers,
  busyKey,
  onSetVerification,
}: {
  providers: ProviderDto[];
  busyKey: string | null;
  onSetVerification: (provider: ProviderDto, status: string) => void;
}) {
  const online = providers.filter((p) => p.availability && p.verification_status === "verified").length;
  const pending = providers.filter((p) => p.verification_status === "pending_verification").length;
  const suspended = providers.filter((p) => p.verification_status === "suspended" || p.verification_status === "rejected").length;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 text-xs text-mist-400">
        <span className="chip">
          <UsersIcon className="h-3.5 w-3.5" />
          {providers.length} demo providers
        </span>
        <span className="chip border-signal-400/30 text-signal-200">{online} online &amp; verified</span>
        <span className="chip border-warn-400/30 text-warn-300">{pending} pending verification</span>
        <span className="chip border-alert-400/30 text-alert-300">{suspended} suspended / rejected</span>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {providers.map((provider) => {
          const busy = busyKey === `verify-${provider.id}`;
          return (
            <article key={provider.id} className="card card-pad flex flex-col gap-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                  <h2 className="text-base font-semibold leading-snug text-mist-50">{provider.business_name}</h2>
                  <p className="text-xs text-mist-500">{provider.address}</p>
                </div>
                <span className="chip shrink-0">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      provider.availability && provider.verification_status === "verified"
                        ? "animate-dot bg-signal-400"
                        : "bg-mist-500"
                    }`}
                    aria-hidden="true"
                  />
                  {provider.availability ? "Available" : "Offline"}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-semibold ${verificationClasses(
                    provider.verification_status,
                  )}`}
                >
                  {provider.verification_label}
                </span>
                <span className="chip">{titleCase(provider.category)}</span>
              </div>

              <p className="text-sm leading-relaxed text-mist-400">{provider.description}</p>

              <dl className="grid grid-cols-3 gap-2 text-sm">
                <div>
                  <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Rating</dt>
                  <dd className="tabular mt-0.5 text-mist-100">{provider.rating.toFixed(1)} ★</dd>
                </div>
                <div>
                  <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Jobs</dt>
                  <dd className="tabular mt-0.5 text-mist-100">{provider.completed_jobs}</dd>
                </div>
                <div>
                  <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Radius</dt>
                  <dd className="tabular mt-0.5 text-mist-100">{provider.service_radius_km} km</dd>
                </div>
              </dl>

              <div className="space-y-1.5">
                {provider.services.map((service) => (
                  <div
                    key={service.service_type}
                    className="flex items-center justify-between gap-3 rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 text-sm"
                  >
                    <span className="flex items-center gap-2 text-mist-200">
                      <ServiceIcon serviceType={service.service_type} className="h-4 w-4 text-signal-300" />
                      {titleCase(service.service_type)}
                    </span>
                    <span className="tabular text-xs text-mist-400">
                      {money(service.base_price_minor, service.currency)} · ~{service.default_eta_minutes} min
                    </span>
                  </div>
                ))}
              </div>

              <div className="mt-auto flex flex-wrap items-center justify-end gap-2 border-t border-white/[0.07] pt-4">
                {provider.verification_status === "pending_verification" ? (
                  <button
                    className="btn-primary btn-sm"
                    type="button"
                    disabled={busy}
                    onClick={() => onSetVerification(provider, "verified")}
                  >
                    {busy ? "Updating…" : "Verify provider"}
                  </button>
                ) : null}
                {provider.verification_status === "verified" ? (
                  <button
                    className="btn-ghost btn-sm"
                    type="button"
                    disabled={busy}
                    onClick={() => onSetVerification(provider, "suspended")}
                  >
                    {busy ? "Updating…" : "Suspend"}
                  </button>
                ) : null}
                {provider.verification_status === "suspended" || provider.verification_status === "rejected" ? (
                  <button
                    className="btn-primary btn-sm"
                    type="button"
                    disabled={busy}
                    onClick={() => onSetVerification(provider, "verified")}
                  >
                    {busy ? "Updating…" : "Reinstate"}
                  </button>
                ) : null}
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Directory, call routing & SMS knowledge                              */
/* ------------------------------------------------------------------ */
function routeTone(status: string): string {
  if (["completed", "connected"].includes(status)) return "border-signal-400/40 bg-signal-400/10 text-signal-200";
  if (["requested", "dialing"].includes(status)) return "border-warn-400/35 bg-warn-400/10 text-warn-300";
  if (["failed", "cancelled"].includes(status)) return "border-alert-400/40 bg-alert-500/10 text-alert-300";
  return "border-white/10 bg-white/[0.04] text-mist-400";
}

function DirectoryTab({
  contacts,
  routes,
  knowledge,
}: {
  contacts: DirectoryContactDto[];
  routes: CallRouteDto[];
  knowledge: KnowledgeEntryDto[];
}) {
  return (
    <div className="space-y-5">
      <section className="card overflow-hidden" aria-labelledby="routes-heading">
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
          <h2 id="routes-heading" className="text-sm font-semibold text-mist-100">
            Call routing history
          </h2>
          <span className="text-xs text-mist-500">{routes.length} recent</span>
        </div>
        {routes.length === 0 ? (
          <p className="muted card-pad">
            No calls routed yet. When a caller asks ONECALL to be connected to a business in the
            directory (for example &ldquo;I need to talk to GTBank customer support&rdquo;), the attempt
            is recorded here with its transfer or bridge status.
          </p>
        ) : (
          <ul className="max-h-[320px] divide-y divide-white/[0.06] overflow-y-auto">
            {routes.map((route) => (
              <li key={route.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
                <div className="min-w-0 space-y-0.5">
                  <p className="text-sm font-medium text-mist-100">{route.label}</p>
                  <p className="text-xs text-mist-500">
                    {route.caller_phone_masked || "unknown caller"} · destination{" "}
                    <span className="font-mono">{route.destination_masked}</span> · {timeAgo(route.created_at)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="chip">{route.mode === "bridge" ? "Outbound bridge" : "Transfer"}</span>
                  <span
                    className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-semibold ${routeTone(
                      route.status,
                    )}`}
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                    {route.status_label}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <section className="card overflow-hidden" aria-labelledby="directory-heading">
          <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
            <h2 id="directory-heading" className="text-sm font-semibold text-mist-100">
              Contact directory
            </h2>
            <span className="text-xs text-mist-500">{contacts.length} entries</span>
          </div>
          {contacts.length === 0 ? (
            <p className="muted card-pad">No directory contacts configured.</p>
          ) : (
            <ul className="divide-y divide-white/[0.06]">
              {contacts.map((contact) => (
                <li key={contact.id} className="space-y-2 px-5 py-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-mist-50">{contact.display_name}</p>
                      <p className="text-xs text-mist-500">
                        {contact.organization}
                        {contact.department ? ` · ${contact.department}` : ""}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {contact.is_demo ? (
                        <span className="chip border-warn-400/30 text-warn-300">DEMO ENTRY</span>
                      ) : null}
                      <span
                        className={`chip ${
                          contact.active
                            ? "border-signal-400/30 text-signal-200"
                            : "border-white/10 text-mist-500"
                        }`}
                      >
                        {contact.active ? "Active" : "Inactive"}
                      </span>
                    </div>
                  </div>
                  <p className="font-mono text-xs text-mist-300">
                    {contact.phone_numbers.length ? contact.phone_numbers.join(" · ") : "No number stored"}
                  </p>
                  {contact.description ? (
                    <p className="text-xs leading-relaxed text-mist-500">{contact.description}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          <p className="border-t border-white/[0.07] px-5 py-3 text-[11px] leading-relaxed text-mist-500">
            Demo entries use fictional placeholder numbers (+1 555 0100–0199 is a reserved range).
            Update numbers through PATCH /api/ops/directory/&#123;id&#125; before enabling live routing.
          </p>
        </section>

        <section className="card overflow-hidden" aria-labelledby="knowledge-heading">
          <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
            <h2 id="knowledge-heading" className="text-sm font-semibold text-mist-100">
              SMS information library
            </h2>
            <span className="text-xs text-mist-500">{knowledge.length} entries</span>
          </div>
          {knowledge.length === 0 ? (
            <p className="muted card-pad">No information entries configured.</p>
          ) : (
            <ul className="max-h-[460px] divide-y divide-white/[0.06] overflow-y-auto">
              {knowledge.map((entry) => (
                <li key={entry.id} className="space-y-1.5 px-5 py-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-mist-50">{entry.title}</p>
                    <div className="flex items-center gap-1.5">
                      <span className="chip">{titleCase(entry.category)}</span>
                      {entry.source === "llm_agent" ? (
                        <span className="chip border-signal-400/40 bg-signal-400/10 text-signal-200">AI-GENERATED</span>
                      ) : entry.is_demo ? (
                        <span className="chip border-warn-400/30 text-warn-300">DEMO CONTENT</span>
                      ) : null}
                    </div>
                  </div>
                  <p className="text-xs leading-relaxed text-mist-400">{entry.summary}</p>
                  <p className="text-[11px] text-mist-500">
                    {entry.source === "llm_agent"
                      ? "Generated by the LLM agent on demand and stored here so future calls reuse it"
                      : "Seeded demo content"}{" "}
                    · keywords: {entry.keywords.slice(0, 4).join(", ")}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Audit                                                               */
/* ------------------------------------------------------------------ */
function AuditTab({ audit }: { audit: AuditDto[] }) {
  return (
    <section className="card overflow-hidden" aria-labelledby="audit-heading">
      <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
        <h2 id="audit-heading" className="flex items-center gap-2 text-sm font-semibold text-mist-100">
          <ShieldIcon className="h-4 w-4 text-signal-300" />
          Audit trail
        </h2>
        <span className="text-xs text-mist-500">{audit.length} most recent events</span>
      </div>
      {audit.length === 0 ? (
        <p className="muted card-pad">No audit events recorded yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead>
              <tr className="text-[11px] uppercase tracking-wider text-mist-500">
                <th className="px-5 py-3 font-medium">Time</th>
                <th className="px-5 py-3 font-medium">Actor</th>
                <th className="px-5 py-3 font-medium">Action</th>
                <th className="px-5 py-3 font-medium">Resource</th>
                <th className="px-5 py-3 font-medium">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {audit.map((event) => (
                <tr key={event.id} className="align-top">
                  <td className="tabular whitespace-nowrap px-5 py-3 text-xs text-mist-400">
                    {formatDateTime(event.created_at)}
                  </td>
                  <td className="px-5 py-3 text-xs text-mist-300">
                    <span className="font-medium text-mist-200">{event.actor_type}</span>
                    {event.actor_id ? <span className="block truncate font-mono text-[11px] text-mist-500">{event.actor_id}</span> : null}
                  </td>
                  <td className="px-5 py-3 text-xs font-medium text-mist-100">{humanizeEvent(event.action)}</td>
                  <td className="px-5 py-3 text-xs text-mist-400">
                    {event.resource_type || "—"}
                    {event.resource_id ? (
                      <span className="block truncate font-mono text-[11px] text-mist-500">{event.resource_id}</span>
                    ) : null}
                  </td>
                  <td className="max-w-[280px] px-5 py-3 font-mono text-[11px] leading-relaxed text-mist-500">
                    <span className="line-clamp-2 break-all">
                      {Object.keys(event.details ?? {}).length ? JSON.stringify(event.details) : "—"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
