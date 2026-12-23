"use client";

import Link from "next/link";
import { useState } from "react";
import type { ReactNode } from "react";
import { Brand } from "@/components/Brand";
import { SiteFooter } from "@/components/SiteChrome";
import { StatusBadge } from "@/components/StatusBadge";
import { Timeline } from "@/components/Timeline";
import { AlertIcon, CheckIcon, ClockIcon, MapPinIcon, ShieldIcon } from "@/components/icons";
import { ApiError, api } from "@/lib/api";
import { cap, formatDateTime, timeAgo } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import type { BookingDto } from "@/lib/types";

const ACCEPTED_STATUSES = new Set([
  "PROVIDER_ACCEPTED",
  "PROVIDER_EN_ROUTE",
  "PROVIDER_ARRIVED",
  "IN_PROGRESS",
  "COMPLETED",
]);

export function CallerTracking({ bookingId }: { bookingId: string }) {
  const { data, error, loading, refresh } = usePolling(
    () => api<BookingDto>(`/api/caller/bookings/${encodeURIComponent(bookingId)}`),
    4000,
  );
  const [confirming, setConfirming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  async function cancelBooking() {
    setCancelling(true);
    setActionError(null);
    try {
      await api<BookingDto>(`/api/caller/bookings/${encodeURIComponent(bookingId)}/cancel`, {
        method: "POST",
        body: { reason: "Cancelled by caller from the tracking page" },
      });
      setConfirming(false);
      await refresh();
    } catch (err) {
      setActionError(err instanceof ApiError || err instanceof Error ? err.message : "Could not cancel the booking.");
    } finally {
      setCancelling(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-white/[0.07] bg-ink-950/80 backdrop-blur-xl">
        <div className="container-page flex h-16 items-center justify-between gap-4">
          <Brand />
          <Link href="/" className="btn-ghost btn-sm">
            Home
          </Link>
        </div>
      </header>

      <main className="container-page flex-1 py-10">
        <div className="mx-auto max-w-3xl space-y-6">
          {loading && !data ? (
            <div className="card card-pad">
              <p className="muted">Loading your booking…</p>
            </div>
          ) : null}

          {error && !data ? (
            <div className="card card-pad space-y-4">
              <span className="grid h-11 w-11 place-items-center rounded-xl border border-alert-400/30 bg-alert-500/10 text-alert-300">
                <AlertIcon />
              </span>
              <div className="space-y-1.5">
                <h1 className="text-xl font-semibold text-mist-50">We couldn&apos;t find that booking</h1>
                <p className="muted">
                  Check that you opened the full link from your confirmation SMS. If you called
                  ONECALL, ask for your booking reference again.
                </p>
              </div>
              <Link href="/" className="btn-ghost btn-sm self-start">
                Back to ONECALL
              </Link>
            </div>
          ) : null}

          {data ? (
            <>
              <section className="card card-pad space-y-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="space-y-2">
                    <p className="eyebrow">Booking {data.reference}</p>
                    <h1 className="text-2xl font-semibold tracking-tight text-mist-50 sm:text-3xl">
                      {data.status_label}
                    </h1>
                    <p className="text-xs text-mist-500">Updated {timeAgo(data.updated_at)} · auto-refreshes every 4 seconds</p>
                  </div>
                  <StatusBadge status={data.status} label={data.status_label} />
                </div>

                {ACCEPTED_STATUSES.has(data.status) && data.provider ? (
                  <div className="flex flex-col gap-4 rounded-2xl border border-signal-400/25 bg-signal-400/[0.07] p-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="space-y-1">
                      <p className="text-xs font-semibold uppercase tracking-wider text-signal-300">
                        {data.status === "COMPLETED" ? "Service completed" : "Provider accepted"}
                      </p>
                      <p className="text-lg font-semibold text-mist-50">{data.provider.business_name}</p>
                      <p className="text-xs text-mist-400">
                        {data.provider.rating.toFixed(1)} ★ · {data.provider.verification_label} · demo provider
                      </p>
                    </div>
                    {data.status !== "COMPLETED" && data.eta_minutes ? (
                      <div className="tabular shrink-0 rounded-xl border border-white/10 bg-ink-950/50 px-5 py-3 text-center">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-mist-400">Estimated arrival</p>
                        <p className="mt-1 text-2xl font-semibold text-signal-200">{data.eta_minutes} min</p>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {data.status === "OFFERED_TO_PROVIDER" && data.offer ? (
                  <div className="rounded-2xl border border-warn-400/25 bg-warn-400/[0.06] px-4 py-3 text-sm text-warn-300">
                    Waiting for {data.offer.provider_name ?? "the provider"} to confirm the request. You
                    will be notified as soon as they respond.
                  </div>
                ) : null}

                {data.status === "CANCELLED" ? (
                  <div className="rounded-2xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm text-mist-300">
                    This booking was cancelled{data.cancel_reason ? `: ${data.cancel_reason}` : "."} No charge has been made.
                  </div>
                ) : null}

                {data.status === "EXPIRED" ? (
                  <div className="rounded-2xl border border-alert-400/30 bg-alert-500/10 px-4 py-3 text-sm text-alert-300">
                    No provider accepted this request. A human coordinator has been alerted to help.
                  </div>
                ) : null}

                <dl className="grid gap-4 border-t border-white/[0.07] pt-5 sm:grid-cols-2">
                  <Detail icon={<CheckIcon className="h-4 w-4" />} label="Service" value={cap(data.service_label)} />
                  <Detail icon={<ShieldIcon className="h-4 w-4" />} label="Quote" value={`${data.amount_display} · demo price`} />
                  <Detail icon={<MapPinIcon className="h-4 w-4" />} label="Location" value={data.location_text || "—"} />
                  <Detail icon={<ClockIcon className="h-4 w-4" />} label="Requested" value={formatDateTime(data.created_at)} />
                </dl>
                {data.description ? (
                  <p className="rounded-xl border border-white/[0.07] bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-mist-300">
                    “{data.description}”
                  </p>
                ) : null}

                {data.can_cancel ? (
                  <div className="border-t border-white/[0.07] pt-5">
                    {actionError ? (
                      <p role="alert" className="mb-3 rounded-xl border border-alert-400/40 bg-alert-500/10 px-3.5 py-2.5 text-sm text-alert-300">
                        {actionError}
                      </p>
                    ) : null}
                    {confirming ? (
                      <div className="flex flex-col gap-3 rounded-xl border border-alert-400/30 bg-alert-500/[0.07] p-4 sm:flex-row sm:items-center sm:justify-between">
                        <p className="text-sm text-mist-200">Cancel this booking? No charge will be made.</p>
                        <div className="flex gap-2">
                          <button className="btn-danger btn-sm" onClick={cancelBooking} disabled={cancelling}>
                            {cancelling ? "Cancelling…" : "Yes, cancel booking"}
                          </button>
                          <button className="btn-ghost btn-sm" onClick={() => setConfirming(false)} disabled={cancelling}>
                            Keep booking
                          </button>
                        </div>
                      </div>
                    ) : (
                      <button className="btn-ghost btn-sm" onClick={() => setConfirming(true)}>
                        Cancel this request
                      </button>
                    )}
                  </div>
                ) : null}
              </section>

              <section className="card card-pad space-y-5">
                <div className="space-y-1">
                  <h2 className="text-lg font-semibold text-mist-50">Request timeline</h2>
                  <p className="muted">Every step is recorded as an event. Status only changes when the backend confirms it.</p>
                </div>
                <Timeline events={data.events ?? []} />
              </section>

              <p className="text-xs leading-relaxed text-mist-500">
                Providers, quotes and arrival estimates are demonstration data. Emergency escalation in
                this demo is simulated — in a real emergency call 112.
              </p>
            </>
          ) : null}
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}

function Detail({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-white/10 bg-white/[0.03] text-mist-300">
        {icon}
      </span>
      <div className="min-w-0">
        <dt className="text-[11px] font-medium uppercase tracking-wider text-mist-500">{label}</dt>
        <dd className="mt-0.5 break-words text-sm font-medium text-mist-100">{value}</dd>
      </div>
    </div>
  );
}
