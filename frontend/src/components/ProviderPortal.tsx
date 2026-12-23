"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Brand } from "@/components/Brand";
import { LoginForm } from "@/components/LoginForm";
import { ServiceIcon } from "@/components/ServiceIcon";
import { StatusBadge } from "@/components/StatusBadge";
import {
  ClockIcon,
  LogOutIcon,
  MapPinIcon,
  RefreshIcon,
  ShieldIcon,
} from "@/components/icons";
import { api } from "@/lib/api";
import { cap, formatDateTime, money, secondsLeft, titleCase } from "@/lib/format";
import { useLiveEvents, useNow, usePolling, useStoredSession } from "@/lib/hooks";
import type { StoredSession } from "@/lib/hooks";
import type { BookingDto, OfferWithBooking, ProviderDto, UserInfo } from "@/lib/types";

const NEXT_ACTION: Record<string, { status: string; label: string }> = {
  PROVIDER_ACCEPTED: { status: "PROVIDER_EN_ROUTE", label: "Start driving" },
  PROVIDER_EN_ROUTE: { status: "PROVIDER_ARRIVED", label: "I've arrived" },
  PROVIDER_ARRIVED: { status: "IN_PROGRESS", label: "Start work" },
  IN_PROGRESS: { status: "COMPLETED", label: "Complete job" },
};

const AUTH_ERROR_PATTERN = /token|not authenticated|not found or inactive/i;

export function ProviderPortal() {
  const { session, ready, save, clear } = useStoredSession<UserInfo>("onecall_provider_session");

  if (!ready) {
    return (
      <PortalFrame>
        <div className="card card-pad">
          <p className="muted">Loading provider portal…</p>
        </div>
      </PortalFrame>
    );
  }

  if (!session) {
    return (
      <PortalFrame>
        <LoginForm
          title="Provider portal"
          subtitle="Sign in to go online, review incoming job offers, and update the jobs you have accepted."
          onSubmit={async (email, password) => {
            const result = await api<{ access_token: string; user: UserInfo }>("/api/auth/login", {
              method: "POST",
              body: { email, password },
            });
            if (result.user.role !== "provider") {
              throw new Error(
                "This is not a provider account. Operations and admin users should use the operations dashboard.",
              );
            }
            save({ token: result.access_token, user: result.user });
          }}
          demoHint={
            <>
              <span className="font-medium text-mist-300">Demo provider accounts</span> — password{" "}
              <code className="font-mono text-mist-200">OneCall-Demo-2027!</code> unless you changed{" "}
              <code className="font-mono">DEMO_PASSWORD</code>:
              <br />
              <code className="font-mono text-mist-300">lekki.motorcare@onecall.demo</code> · Lekki Motorcare
              <br />
              <code className="font-mono text-mist-300">ajah.mechanics@onecall.demo</code> · Ajah Express Mechanics
              <br />
              <code className="font-mono text-mist-300">powerfix.electricians@onecall.demo</code> · Lekki PowerFix
            </>
          }
        />
      </PortalFrame>
    );
  }

  return <ProviderWorkspace session={session} onSignOut={clear} />;
}

function PortalFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="tw-topbar">
        <div className="container-page flex h-16 items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Brand />
            <span className="chip hidden sm:inline-flex">Provider portal</span>
          </div>
          <div className="flex items-center gap-2">
            <Link href="/" className="btn-ghost btn-sm">
              Home
            </Link>
            <Link href="/ops" className="btn-ghost btn-sm">
              Operations
            </Link>
          </div>
        </div>
      </header>
      <main className="container-page flex flex-1 items-start justify-center py-14 sm:py-20">
        {children}
      </main>
    </div>
  );
}

function ProviderWorkspace({
  session,
  onSignOut,
}: {
  session: StoredSession<UserInfo>;
  onSignOut: () => void;
}) {
  const token = session.token;
  const now = useNow(1000);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [availabilityBusy, setAvailabilityBusy] = useState(false);
  const [etaDraft, setEtaDraft] = useState<Record<string, string>>({});

  const profile = usePolling<ProviderDto>(() => api<ProviderDto>("/api/provider/profile", { token }), 15000);
  const offers = usePolling<OfferWithBooking[]>(
    () => api<{ offers: OfferWithBooking[] }>("/api/provider/offers", { token }).then((r) => r.offers),
    4000,
  );
  const jobs = usePolling<BookingDto[]>(
    () => api<{ jobs: BookingDto[] }>("/api/provider/jobs", { token }).then((r) => r.jobs),
    5000,
  );

  const refreshProfile = profile.refresh;
  const refreshOffers = offers.refresh;
  const refreshJobs = jobs.refresh;
  const refreshAll = useCallback(() => {
    void refreshProfile();
    void refreshOffers();
    void refreshJobs();
  }, [refreshProfile, refreshOffers, refreshJobs]);

  const live = useLiveEvents(token, refreshAll);

  useEffect(() => {
    const combined = [profile.error, offers.error, jobs.error].filter(Boolean).join(" ");
    if (combined && AUTH_ERROR_PATTERN.test(combined)) onSignOut();
  }, [profile.error, offers.error, jobs.error, onSignOut]);

  async function runAction(key: string, action: () => Promise<unknown>) {
    setBusyId(key);
    setActionError(null);
    try {
      await action();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusyId(null);
      refreshAll();
    }
  }

  async function toggleAvailability() {
    if (!profile.data) return;
    setAvailabilityBusy(true);
    setActionError(null);
    try {
      await api("/api/provider/availability", {
        method: "PATCH",
        token,
        body: { available: !profile.data.availability },
      });
      await refreshProfile();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not update availability.");
    } finally {
      setAvailabilityBusy(false);
    }
  }

  function acceptOffer(offer: OfferWithBooking) {
    const raw = etaDraft[offer.id];
    const parsed = raw ? Number(raw) : offer.eta_minutes;
    const eta = Number.isFinite(parsed) ? Math.min(240, Math.max(5, Math.round(parsed))) : offer.eta_minutes;
    void runAction(`accept-${offer.id}`, () =>
      api(`/api/provider/offers/${offer.id}/accept`, {
        method: "POST",
        token,
        body: { eta_minutes: eta, note: "Accepted from the provider portal" },
      }),
    );
  }

  function declineOffer(offer: OfferWithBooking) {
    void runAction(`decline-${offer.id}`, () =>
      api(`/api/provider/offers/${offer.id}/decline`, {
        method: "POST",
        token,
        body: { reason: "Not available right now" },
      }),
    );
  }

  function advanceJob(job: BookingDto, nextStatus: string) {
    void runAction(`job-${job.id}`, () =>
      api(`/api/provider/jobs/${job.id}/status`, { method: "POST", token, body: { status: nextStatus } }),
    );
  }

  const provider = profile.data;
  const incoming = offers.data ?? [];
  const activeJobs = (jobs.data ?? []).filter((job) => job.is_active && job.status !== "OFFERED_TO_PROVIDER");
  const historyJobs = (jobs.data ?? []).filter((job) => !job.is_active);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="tw-topbar">
        <div className="container-page flex h-16 items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Brand />
            <span className="hidden h-6 w-px bg-white/10 sm:block" aria-hidden="true" />
            <span className="hidden text-sm font-semibold text-mist-50 sm:block">Provider workspace</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden items-center gap-1.5 text-xs text-mist-400 sm:flex">
              <span className={`h-2 w-2 rounded-full ${live ? "animate-dot bg-signal-400" : "bg-mist-500"}`} aria-hidden="true" />
              {live ? "Live" : "Polling"}
            </span>
            <span className="hidden max-w-[220px] truncate text-xs text-mist-400 md:block">
              {provider?.business_name ?? session.user.display_name}
            </span>
            <button className="btn-ghost btn-sm" onClick={onSignOut} type="button">
              <LogOutIcon className="h-4 w-4" />
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="container-page flex-1 space-y-8 py-8">
        {actionError ? (
          <p role="alert" className="rounded-xl border border-alert-400/40 bg-alert-500/10 px-4 py-3 text-sm text-alert-300">
            {actionError}
          </p>
        ) : null}

        {/* Profile + availability */}
        <section className="card card-pad flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight text-mist-50 sm:text-2xl">
                {provider?.business_name ?? session.user.display_name}
              </h1>
              <span className="chip border-signal-400/30 text-signal-200">
                <ShieldIcon className="h-3.5 w-3.5" />
                {provider?.verification_label ?? "DEMO VERIFIED"}
              </span>
            </div>
            <p className="muted max-w-2xl">
              {provider?.description ?? (profile.error ? `Could not load profile: ${profile.error}` : "Loading your provider profile…")}
            </p>
            {provider ? (
              <>
                <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-mist-400">
                  <span>{provider.rating.toFixed(1)} ★ rating</span>
                  <span>{provider.completed_jobs} completed jobs</span>
                  <span className="inline-flex items-center gap-1">
                    <MapPinIcon className="h-3.5 w-3.5" />
                    {provider.address}
                  </span>
                  <span>Serves a {provider.service_radius_km} km radius</span>
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {provider.services.map((service) => (
                    <span key={service.service_type} className="chip">
                      <ServiceIcon serviceType={service.service_type} className="h-3.5 w-3.5" />
                      {titleCase(service.service_type)} · {money(service.base_price_minor, service.currency)} · ~
                      {service.default_eta_minutes} min
                    </span>
                  ))}
                </div>
              </>
            ) : null}
          </div>

          <div className="flex shrink-0 items-center gap-4 rounded-2xl border border-white/10 bg-ink-950/50 px-4 py-3.5">
            <div>
              <p className="text-[11px] font-medium uppercase tracking-wider text-mist-400">Availability</p>
              <p className={`mt-0.5 text-sm font-semibold ${provider?.availability ? "text-signal-200" : "text-mist-400"}`}>
                {provider?.availability ? "Online — receiving offers" : "Offline — not receiving offers"}
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(provider?.availability)}
              aria-label="Toggle availability"
              disabled={!provider || availabilityBusy}
              onClick={toggleAvailability}
              className={`relative h-7 w-12 rounded-full border transition-colors disabled:opacity-50 ${
                provider?.availability ? "border-signal-400/60 bg-signal-400/80" : "border-white/15 bg-white/10"
              }`}
            >
              <span
                className={`absolute top-0.5 h-5 w-5 rounded-full bg-ink-900 shadow transition-transform ${
                  provider?.availability ? "translate-x-6" : "translate-x-0.5"
                }`}
              />
            </button>
          </div>
        </section>

        {/* Incoming offers */}
        <section className="space-y-4" aria-labelledby="offers-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="offers-heading" className="flex items-center gap-2 text-lg font-semibold text-mist-50">
              Incoming offers
              {incoming.length > 0 ? (
                <span className="rounded-full border border-signal-400/30 bg-signal-400/10 px-2 py-0.5 text-[11px] font-semibold text-signal-200">
                  {incoming.length} waiting
                </span>
              ) : null}
            </h2>
            <button className="btn-ghost btn-sm" onClick={() => void refreshAll()} type="button">
              <RefreshIcon className="h-4 w-4" />
              Refresh
            </button>
          </div>

          {incoming.length === 0 ? (
            <div className="card card-pad">
              <p className="muted">
                No open offers right now. Keep this page open — a new offer appears here the moment a
                caller approves a request for one of your services.
              </p>
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {incoming.map((offer) => {
                const left = secondsLeft(offer.expires_at, now);
                const expired = offer.is_expired_locally || left <= 0;
                const accepting = busyId === `accept-${offer.id}`;
                const declining = busyId === `decline-${offer.id}`;
                const busy = busyId !== null;
                return (
                  <article
                    key={offer.id}
                    className={`card card-pad space-y-4 ${expired ? "opacity-70" : "border-signal-400/25"}`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1">
                        <p className="flex items-center gap-2 text-base font-semibold text-mist-50">
                          <ServiceIcon serviceType={offer.booking.service_type} className="h-4.5 w-4.5 text-signal-300" />
                          {cap(offer.booking.service_label)}
                        </p>
                        <p className="font-mono text-xs text-mist-500">
                          {offer.booking.reference} · Offer #{offer.sequence}
                        </p>
                      </div>
                      <span
                        className={`tabular inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                          expired
                            ? "border-white/10 bg-white/[0.04] text-mist-400"
                            : left <= 15
                              ? "border-alert-400/40 bg-alert-500/10 text-alert-300"
                              : "border-warn-400/35 bg-warn-400/10 text-warn-300"
                        }`}
                      >
                        <ClockIcon className="h-3.5 w-3.5" />
                        {expired ? "Expired — awaiting fallback" : `Respond within ${left}s`}
                      </span>
                    </div>

                    {offer.booking.description ? (
                      <p className="rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-2.5 text-sm leading-relaxed text-mist-200">
                        “{offer.booking.description}”
                      </p>
                    ) : null}

                    <dl className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Location</dt>
                        <dd className="mt-0.5 flex items-start gap-1.5 text-mist-100">
                          <MapPinIcon className="mt-0.5 h-4 w-4 shrink-0 text-mist-400" />
                          {offer.booking.location_text || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Quote</dt>
                        <dd className="tabular mt-0.5 text-base font-semibold text-signal-200">{offer.amount_display}</dd>
                      </div>
                    </dl>

                    <div className="flex flex-wrap items-end gap-2.5 border-t border-white/[0.07] pt-4">
                      <div className="w-24">
                        <label className="label" htmlFor={`eta-${offer.id}`}>
                          ETA (min)
                        </label>
                        <input
                          id={`eta-${offer.id}`}
                          className="field px-2.5 py-1.5 text-sm"
                          type="number"
                          min={5}
                          max={240}
                          value={etaDraft[offer.id] ?? String(offer.eta_minutes)}
                          onChange={(event) =>
                            setEtaDraft((prev) => ({ ...prev, [offer.id]: event.target.value }))
                          }
                          disabled={expired || busy}
                        />
                      </div>
                      <button
                        className="btn-primary btn-sm"
                        type="button"
                        onClick={() => acceptOffer(offer)}
                        disabled={expired || busy}
                      >
                        {accepting ? "Accepting…" : "Accept job"}
                      </button>
                      <button
                        className="btn-ghost btn-sm"
                        type="button"
                        onClick={() => declineOffer(offer)}
                        disabled={expired || busy}
                      >
                        {declining ? "Declining…" : "Decline"}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* Active jobs */}
        <section className="space-y-4" aria-labelledby="jobs-heading">
          <h2 id="jobs-heading" className="text-lg font-semibold text-mist-50">
            Active jobs
          </h2>
          {activeJobs.length === 0 ? (
            <div className="card card-pad">
              <p className="muted">No active jobs. Accepted offers appear here so you can update their status.</p>
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {activeJobs.map((job) => {
                const next = NEXT_ACTION[job.status];
                const busy = busyId === `job-${job.id}`;
                return (
                  <article key={job.id} className="card card-pad space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1">
                        <p className="flex items-center gap-2 text-base font-semibold text-mist-50">
                          <ServiceIcon serviceType={job.service_type} className="h-4.5 w-4.5 text-signal-300" />
                          {cap(job.service_label)}
                        </p>
                        <p className="font-mono text-xs text-mist-500">{job.reference}</p>
                      </div>
                      <StatusBadge status={job.status} label={job.status_label} />
                    </div>
                    <p className="text-sm leading-relaxed text-mist-300">{job.description}</p>
                    <dl className="grid grid-cols-3 gap-3 text-sm">
                      <div>
                        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Location</dt>
                        <dd className="mt-0.5 text-mist-100">{job.location_text}</dd>
                      </div>
                      <div>
                        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">Quote</dt>
                        <dd className="tabular mt-0.5 text-mist-100">{job.amount_display}</dd>
                      </div>
                      <div>
                        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">ETA</dt>
                        <dd className="tabular mt-0.5 text-mist-100">{job.eta_minutes ? `${job.eta_minutes} min` : "—"}</dd>
                      </div>
                    </dl>
                    <div className="flex items-center justify-between gap-3 border-t border-white/[0.07] pt-4">
                      <span className="text-xs text-mist-500">Accepted {formatDateTime(job.accepted_at)}</span>
                      {next ? (
                        <button
                          className="btn-primary btn-sm"
                          type="button"
                          disabled={busy}
                          onClick={() => advanceJob(job, next.status)}
                        >
                          {busy ? "Updating…" : next.label}
                        </button>
                      ) : null}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* History */}
        <section className="space-y-4" aria-labelledby="history-heading">
          <h2 id="history-heading" className="text-lg font-semibold text-mist-50">
            Job history
          </h2>
          {historyJobs.length === 0 ? (
            <div className="card card-pad">
              <p className="muted">Completed, cancelled and expired jobs will be listed here.</p>
            </div>
          ) : (
            <div className="card divide-y divide-white/[0.06] overflow-hidden">
              {historyJobs.map((job) => (
                <div key={job.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-sm font-medium text-mist-100">
                      <span className="font-mono text-xs text-mist-400">{job.reference}</span> · {job.service_label}
                    </p>
                    <p className="truncate text-xs text-mist-500">
                      {job.location_text} · {formatDateTime(job.updated_at)}
                    </p>
                  </div>
                  <StatusBadge status={job.status} label={job.status_label} />
                </div>
              ))}
            </div>
          )}
        </section>

        <p className="text-xs leading-relaxed text-mist-500">
          Demo environment. Provider identities, prices and arrival estimates are demonstration data.
          Accepting an offer writes a database event that the voice agent reads before it confirms
          anything to the caller.
        </p>
      </main>
    </div>
  );
}
