import { eventDotClasses, formatTimeSeconds, humanizeEvent } from "@/lib/format";
import type { DispatchEventDto } from "@/lib/types";

export function Timeline({
  events,
  empty = "No activity has been recorded yet.",
}: {
  events: DispatchEventDto[];
  empty?: string;
}) {
  if (!events.length) return <p className="muted">{empty}</p>;
  return (
    <ol className="relative space-y-4 border-l border-white/10 pl-5">
      {events.map((event) => (
        <li key={event.id} className="relative">
          <span
            className={`absolute -left-[26px] mt-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-ink-900 ${eventDotClasses(event.event_type)}`}
            aria-hidden="true"
          />
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
            <p className="text-sm font-medium text-mist-100">{humanizeEvent(event.event_type)}</p>
            <time className="tabular text-xs text-mist-500" dateTime={event.created_at}>
              {formatTimeSeconds(event.created_at)}
            </time>
          </div>
          {event.message ? (
            <p className="mt-0.5 text-xs leading-relaxed text-mist-400">{event.message}</p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
