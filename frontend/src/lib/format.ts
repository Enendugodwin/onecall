export function formatTime(iso?: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function formatTimeSeconds(iso?: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function timeAgo(iso?: string | null): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "—";
  const seconds = Math.max(0, Math.floor((Date.now() - then) / 1000));
  if (seconds < 10) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export function money(amountMinor: number | null | undefined, currency = "NGN"): string {
  if (amountMinor === null || amountMinor === undefined) return "—";
  const amount = amountMinor / 100;
  const formatted = Number.isInteger(amount) ? amount.toLocaleString() : amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const symbol: Record<string, string> = { NGN: "₦", USD: "$", GBP: "£", EUR: "€" };
  return `${symbol[currency] ?? `${currency} `}${formatted}`;
}

const EVENT_LABELS: Record<string, string> = {
  service_request_created: "Service request created",
  caller_approved: "Caller approved the quote",
  caller_declined: "Caller declined the quote",
  booking_created: "Booking created",
  booking_pending_caller_approval: "Awaiting caller approval",
  booking_approved: "Booking approved",
  booking_offered: "Sent to provider",
  offer_sent: "Offer sent to provider",
  offer_expired: "Offer timed out",
  provider_accepted: "Provider accepted",
  provider_declined: "Provider declined",
  fallback_started: "Finding the next provider",
  fallback_offer_sent: "Offer sent to next provider",
  no_provider_available: "No provider available",
  booking_provider_en_route: "Provider en route",
  booking_provider_arrived: "Provider arrived",
  booking_in_progress: "Service in progress",
  booking_completed: "Service completed",
  booking_cancelled: "Booking cancelled",
  escalated_to_human: "Escalated to a human coordinator",
  emergency_incident_created: "Emergency incident created",
  emergency_location_captured: "Emergency location captured",
  emergency_acknowledged_by_operator: "Operator acknowledged",
  emergency_incident_closed: "Emergency incident closed",
};

export function humanizeEvent(type: string): string {
  return EVENT_LABELS[type] ?? type.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function statusClasses(status: string): string {
  switch (status) {
    case "OFFERED_TO_PROVIDER":
    case "PENDING_CALLER_APPROVAL":
    case "APPROVED":
    case "DRAFT":
    case "acknowledged":
      return "border-warn-400/35 bg-warn-400/10 text-warn-300";
    case "PROVIDER_ACCEPTED":
    case "PROVIDER_EN_ROUTE":
    case "PROVIDER_ARRIVED":
    case "IN_PROGRESS":
    case "COMPLETED":
      return "border-signal-400/40 bg-signal-400/10 text-signal-200";
    case "open":
      return "border-alert-400/50 bg-alert-500/15 text-alert-300";
    default:
      return "border-white/10 bg-white/[0.04] text-mist-400";
  }
}

export function incidentClasses(status: string): string {
  return statusClasses(status);
}

export function eventDotClasses(type: string): string {
  if (type.includes("accepted") || type.includes("completed") || type.includes("approved")) return "bg-signal-400";
  if (type.includes("declined") || type.includes("expired") || type.includes("cancelled") || type.includes("no_provider")) return "bg-alert-400";
  if (type.includes("emergency") || type.includes("escalated")) return "bg-warn-400";
  return "bg-mist-400";
}

export function secondsLeft(expiresAt: string, now: number): number {
  return Math.max(0, Math.floor((new Date(expiresAt).getTime() - now) / 1000));
}

export function titleCase(value: string): string {
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Capitalise the first letter of a sentence-like label without touching the rest. */
export function cap(value: string): string {
  return value ? value.charAt(0).toUpperCase() + value.slice(1) : value;
}
