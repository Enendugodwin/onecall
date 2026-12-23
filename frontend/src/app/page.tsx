"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { SiteFooter, SiteHeader } from "@/components/SiteChrome";
import { ServiceIcon } from "@/components/ServiceIcon";
import {
  AlertIcon,
  ArrowRightIcon,
  CheckIcon,
  MapPinIcon,
  PhoneIcon,
  ShieldIcon,
  UsersIcon,
} from "@/components/icons";
import { api } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import type { Catalog, HealthInfo } from "@/lib/types";

const FALLBACK_SERVICES = [
  { service_type: "mechanic", label: "Mechanic", available_providers: 0 },
  { service_type: "towing", label: "Towing & recovery", available_providers: 0 },
  { service_type: "electrician", label: "Electrician", available_providers: 0 },
  { service_type: "plumber", label: "Plumber", available_providers: 0 },
  { service_type: "technician", label: "Appliance technician", available_providers: 0 },
];

const SERVICE_BLURBS: Record<string, string> = {
  mechanic: "Mobile mechanics for breakdowns, batteries, tyres and diagnostics.",
  towing: "Tow trucks and vehicle recovery when the car cannot be driven.",
  electrician: "Sockets, wiring, breakers and power faults at home.",
  plumber: "Leaks, blocked drains, taps and burst pipes.",
  technician: "Air conditioners, fridges and other home appliances.",
};

const STEPS = [
  {
    number: "01",
    title: "Say what you need",
    body: "Call ONECALL and describe the problem in your own words — a breakdown on Lekki-Epe Expressway, a dead socket, a leaking pipe. No menus, no app.",
  },
  {
    number: "02",
    title: "Confirm your location",
    body: "ONECALL captures where you are, checks you are safe when it matters, and searches verified, available demo providers nearby.",
  },
  {
    number: "03",
    title: "Approve the quote",
    body: "Hear the provider, the price and an estimated arrival. Nothing is sent until you explicitly say yes.",
  },
  {
    number: "04",
    title: "The provider accepts",
    body: "The offer lands in the provider portal. Only when they accept does ONECALL confirm your booking and text you the tracking link.",
  },
];

const CAPABILITIES = [
  "Government guides: FRSC, NIS, NIMC, FIRS, CAC",
  "SMS checklists & official links",
  "SMS directions & tracking links",
  "Text details during a call",
  "Call routing to directory contacts",
  "Recipes & practical info by SMS",
];

export default function HomePage() {
  const router = useRouter();
  const [bookingId, setBookingId] = useState("");
  const { data: health } = usePolling(() => api<HealthInfo>("/api/health"), 30000);
  const { data: catalog } = usePolling(() => api<Catalog>("/api/caller/catalog"), 15000);
  const voiceNumber = health?.voice_number ?? null;
  const services = catalog?.services?.length ? catalog.services : FALLBACK_SERVICES;

  function handleTrack(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const id = bookingId.trim();
    if (id) router.push(`/track/${encodeURIComponent(id)}`);
  }

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />

      <main className="flex-1">
        {/* Hero */}
        <section className="container-page grid items-center gap-12 py-14 sm:py-20 lg:grid-cols-[1.05fr_0.95fr]">
          <div className="animate-rise space-y-7">
            <div className="flex flex-wrap items-center gap-2">
              <span className="chip border-signal-400/30 bg-signal-400/10 text-signal-200">
                <span className="h-1.5 w-1.5 animate-dot rounded-full bg-signal-400" aria-hidden="true" />
                Twilio Voice AI Hackathon · Track 1
              </span>
              <span className="chip">Voice AI service dispatch · Nigeria-first</span>
            </div>

            <h1 className="text-[42px] font-extrabold leading-[1.0] tracking-[-0.04em] text-mist-50 sm:text-[68px]">
              One Number.
              <br />
              One Call.
              <br />
              <span className="hero-accent">Help Comes to You.</span>
            </h1>

            <p className="max-w-xl text-base leading-relaxed text-mist-300 sm:text-lg">
              ONECALL is your always-available personal assistant on one number — book mechanics,
              towing, electricians and plumbers, get plain-language guides for government services
              like a driver&apos;s licence, passport, NIN, TIN or business registration, and have
              checklists, official links, directions and recipes texted to you. It confirms a booking
              only when the provider accepts, and you can text it details while you&apos;re on the call.
            </p>

            <div className="flex flex-wrap items-center gap-3">
              {voiceNumber ? (
                <>
                  <a href={`tel:${voiceNumber.replace(/\s+/g, "")}`} className="btn-primary px-5 py-3 text-base">
                    <PhoneIcon className="h-5 w-5" />
                    Call ONECALL · {voiceNumber}
                  </a>
                  <Link href="/demo" className="btn-ghost px-5 py-3 text-base">
                    Try the interactive demo
                    <ArrowRightIcon className="h-4 w-4" />
                  </Link>
                </>
              ) : (
                <>
                  <Link href="/demo" className="btn-primary px-5 py-3 text-base">
                    Try the interactive demo
                    <ArrowRightIcon className="h-4 w-4" />
                  </Link>
                  <a href="#how" className="btn-ghost px-5 py-3 text-base">
                    See how it works
                  </a>
                </>
              )}
            </div>

            <dl className="grid max-w-lg grid-cols-3 gap-4 pt-2">
              {[
                { icon: MapPinIcon, label: "Location-aware", value: "Lagos demo areas" },
                { icon: ShieldIcon, label: "Approval-gated", value: "No silent bookings" },
                { icon: CheckIcon, label: "Truthful status", value: "DB-backed events" },
              ].map((item) => (
                <div key={item.label} className="space-y-1">
                  <dt className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-mist-500">
                    <item.icon className="h-3.5 w-3.5" />
                    {item.label}
                  </dt>
                  <dd className="text-sm font-medium text-mist-200">{item.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          {/* Conversation preview */}
          <div className="animate-rise card overflow-hidden">
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
              <span className="flex items-center gap-2 text-xs font-medium text-mist-300">
                <span className="h-2 w-2 animate-dot rounded-full bg-signal-400" aria-hidden="true" />
                Roadside rescue · live call flow
              </span>
              <span className="chip">Voice</span>
            </div>
            <div className="space-y-3.5 p-5">
              <Bubble speaker="Caller">My car just broke down around Lekki-Epe Expressway. I need someone to come and help.</Bubble>
              <Bubble speaker="ONECALL">
                I can help arrange roadside assistance. First, are you somewhere safe, away from moving
                traffic?
              </Bubble>
              <Bubble speaker="Caller">Yes, I&apos;m safe. The car won&apos;t start.</Bubble>
              <Bubble speaker="ONECALL">
                I found two available demo providers near Lekki-Epe Expressway. Lekki Motorcare can come
                for 15,000 naira, with an estimated arrival of about 25 minutes if they accept. Should
                I send the request?
              </Bubble>
              <Bubble speaker="Caller">Yes, please.</Bubble>
              <div className="flex items-center gap-2 rounded-xl border border-signal-400/25 bg-signal-400/[0.07] px-3.5 py-2.5 text-xs text-signal-200">
                <CheckIcon className="h-4 w-4 shrink-0" />
                Offer sent to the provider portal → provider accepts → confirmation SMS with tracking link.
              </div>
            </div>
            <p className="border-t border-white/10 px-5 py-3 text-[11px] leading-relaxed text-mist-500">
              Illustrative conversation. Providers, prices and arrival estimates in this demo are
              demonstration data.
            </p>
          </div>
        </section>

        {/* How it works */}
        <section id="how" className="container-page scroll-mt-24 py-16">
          <div className="max-w-2xl space-y-3">
            <p className="eyebrow">How it works</p>
            <h2 className="section-title">It follows through, not just answers.</h2>
            <p className="muted">
              Finding a phone number is not help. ONECALL carries the request from conversation to
              provider acceptance, and records every step.
            </p>
          </div>
          <ol className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {STEPS.map((step) => (
              <li key={step.number} className="card card-pad space-y-3">
                <span className="tabular text-xs font-semibold tracking-[0.2em] text-signal-300">
                  {step.number}
                </span>
                <h3 className="text-base font-semibold text-mist-50">{step.title}</h3>
                <p className="text-sm leading-relaxed text-mist-400">{step.body}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* Services */}
        <section id="services" className="container-page scroll-mt-24 py-16">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div className="max-w-2xl space-y-3">
              <p className="eyebrow">Available now</p>
              <h2 className="section-title">Three workflows, fully built.</h2>
              <p className="muted">
                Roadside assistance and home services run the complete discovery → quote → approval →
                offer → acceptance lifecycle. Emergencies get a separate, safety-first workflow.
              </p>
            </div>
            <Link href="/provider" className="btn-ghost btn-sm shrink-0 self-start sm:self-auto">
              <UsersIcon className="h-4 w-4" />
              Provider portal
            </Link>
          </div>

          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {services.map((service) => (
              <article key={service.service_type} className="card card-pad flex flex-col gap-4">
                <div className="flex items-start justify-between gap-3">
                  <span className="grid h-11 w-11 place-items-center rounded-xl border border-signal-400/25 bg-signal-400/10 text-signal-300">
                    <ServiceIcon serviceType={service.service_type} />
                  </span>
                  <span className="chip">
                    {service.available_providers > 0
                      ? `${service.available_providers} demo provider${service.available_providers === 1 ? "" : "s"} online`
                      : "Demo data loading"}
                  </span>
                </div>
                <div className="space-y-1.5">
                  <h3 className="text-base font-semibold text-mist-50">{service.label}</h3>
                  <p className="text-sm leading-relaxed text-mist-400">
                    {SERVICE_BLURBS[service.service_type] ?? "Find and book a local provider by phone."}
                  </p>
                </div>
              </article>
            ))}

            <article className="card card-pad flex flex-col gap-4 border-alert-400/25 bg-alert-500/[0.05]">
              <div className="flex items-start justify-between gap-3">
                <span className="grid h-11 w-11 place-items-center rounded-xl border border-alert-400/30 bg-alert-500/10 text-alert-300">
                  <AlertIcon />
                </span>
                <span className="chip border-alert-400/30 text-alert-300">Safety-first</span>
              </div>
              <div className="space-y-1.5">
                <h3 className="text-base font-semibold text-mist-50">Emergency assistance</h3>
                <p className="text-sm leading-relaxed text-mist-400">
                  Life-threatening situations are detected immediately and answered with approved 112
                  guidance. When a live safety line is configured, ONECALL can reroute the caller&apos;s
                  call to it or call it on the caller&apos;s behalf; in this demo escalation is simulated
                  and always labelled.
                </p>
              </div>
            </article>
          </div>
          <p className="mt-5 text-xs leading-relaxed text-mist-500">
            {catalog?.demo_notice ??
              "All providers, prices and arrival estimates in this environment are demonstration data."}
          </p>
        </section>

        {/* Beyond the first release */}
        <section className="container-page py-10">
          <div className="card card-pad flex flex-col gap-6 sm:p-8 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-2xl space-y-2">
              <p className="eyebrow">One number, many needs</p>
              <h2 className="text-xl font-semibold tracking-tight text-mist-50 sm:text-2xl">
                One call can book a plumber, explain a passport renewal and receive a long address by text.
              </h2>
              <p className="muted">
                Ask how to renew your passport or get a driver&apos;s licence and ONECALL reads the
                curated guide, then texts the checklist and the official portal link. After a provider
                accepts, it can text you Google Maps directions or the booking&apos;s tracking link. Too
                long to say an address out loud? Text it to ONECALL during the call — the assistant
                reads the SMS from your call and searches providers there. It can also reroute your
                call to a business&apos;s customer-support line in its contact directory, or text you a
                recipe.
              </p>
            </div>
            <ul className="flex max-w-md flex-wrap gap-2" aria-label="Personal-assistant capabilities">
              {CAPABILITIES.map((item) => (
                <li key={item} className="chip">
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Trust */}
        <section id="trust" className="container-page scroll-mt-24 py-16">
          <div className="max-w-2xl space-y-3">
            <p className="eyebrow">Built for trust</p>
            <h2 className="section-title">What ONECALL will never do.</h2>
          </div>
          <div className="mt-10 grid gap-4 md:grid-cols-3">
            <article className="card card-pad space-y-3">
              <span className="grid h-10 w-10 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-signal-300">
                <ShieldIcon />
              </span>
              <h3 className="text-base font-semibold text-mist-50">Book without your yes</h3>
              <p className="text-sm leading-relaxed text-mist-400">
                No non-emergency booking is submitted without explicit approval of the named provider
                and the quoted price. That rule is enforced in the backend, not just the prompt.
              </p>
            </article>
            <article className="card card-pad space-y-3">
              <span className="grid h-10 w-10 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-signal-300">
                <CheckIcon />
              </span>
              <h3 className="text-base font-semibold text-mist-50">Invent a price or an acceptance</h3>
              <p className="text-sm leading-relaxed text-mist-400">
                Prices, availability and ETAs come from stored provider data. A provider is never
                described as accepted or on the way unless the portal recorded that event in the
                database.
              </p>
            </article>
            <article className="card card-pad space-y-3">
              <span className="grid h-10 w-10 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-alert-300">
                <AlertIcon />
              </span>
              <h3 className="text-base font-semibold text-mist-50">Pretend an ambulance was called</h3>
              <p className="text-sm leading-relaxed text-mist-400">
                Emergency calls are never delayed behind a provider search. Callers get concise guidance
                to dial 112; a live transfer or callback only goes to a destination the operator
                configured, and the demo states clearly when escalation is simulated.
              </p>
            </article>
          </div>
        </section>

        {/* Track + portals */}
        <section id="track" className="container-page scroll-mt-24 py-12">
          <div className="grid gap-4 lg:grid-cols-[1.05fr_0.95fr]">
            <div className="card card-pad space-y-5">
              <div className="space-y-1.5">
                <p className="eyebrow">Caller tracking</p>
                <h2 className="text-xl font-semibold tracking-tight text-mist-50">
                  Track a service request
                </h2>
                <p className="muted">
                  Paste the booking link or ID from your confirmation SMS to see the provider, quote
                  and live status.
                </p>
              </div>
              <form onSubmit={handleTrack} className="flex flex-col gap-2.5 sm:flex-row">
                <label className="sr-only" htmlFor="track-id">
                  Booking ID
                </label>
                <input
                  id="track-id"
                  className="field font-mono text-xs sm:text-sm"
                  placeholder="Booking ID from your confirmation link"
                  value={bookingId}
                  onChange={(event) => setBookingId(event.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                />
                <button className="btn-primary shrink-0" type="submit">
                  Track request
                </button>
              </form>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
              <Link href="/provider" className="card card-pad group flex flex-col gap-2 transition-colors hover:border-signal-400/40">
                <span className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-mist-400">
                  Provider portal
                  <ArrowRightIcon className="h-4 w-4 text-signal-300 transition-transform group-hover:translate-x-0.5" />
                </span>
                <p className="text-sm leading-relaxed text-mist-300">
                  Go online, review incoming job offers, accept or decline, share an ETA and update job
                  status.
                </p>
              </Link>
              <Link href="/ops" className="card card-pad group flex flex-col gap-2 transition-colors hover:border-signal-400/40">
                <span className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-mist-400">
                  Operations dashboard
                  <ArrowRightIcon className="h-4 w-4 text-signal-300 transition-transform group-hover:translate-x-0.5" />
                </span>
                <p className="text-sm leading-relaxed text-mist-300">
                  Watch live calls, bookings, offers, emergency incidents and the immutable audit
                  trail as they happen.
                </p>
              </Link>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}

function Bubble({ speaker, children }: { speaker: "Caller" | "ONECALL"; children: ReactNode }) {
  const isCaller = speaker === "Caller";
  return (
    <div className={`flex ${isCaller ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
          isCaller
            ? "rounded-br-md border border-white/10 bg-ink-800 text-mist-200"
            : "rounded-bl-md border border-signal-400/25 bg-signal-400/[0.08] text-mist-100"
        }`}
      >
        <span
          className={`mb-1 block text-[10px] font-semibold uppercase tracking-[0.16em] ${
            isCaller ? "text-mist-500" : "text-signal-300"
          }`}
        >
          {speaker}
        </span>
        {children}
      </div>
    </div>
  );
}
