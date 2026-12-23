import Link from "next/link";

/**
 * ONECALL brand mark styled after the Twilio Console: a red circular emblem
 * with a white glyph, next to a deep-navy wordmark.
 */
export function Brand({ href = "/", withTagline = true }: { href?: string; withTagline?: boolean }) {
  return (
    <Link href={href} className="group inline-flex items-center gap-2.5" aria-label="ONECALL home">
      <span className="grid h-9 w-9 place-items-center rounded-full bg-[#f22f46] text-[#ffffff] shadow-[0_8px_18px_-8px_rgba(242,47,70,0.65)] transition-transform group-hover:scale-[1.04]">
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M21 16.5v2.8a1.8 1.8 0 0 1-2 1.8 18 18 0 0 1-7.8-2.8 17.6 17.6 0 0 1-5.4-5.4A18 18 0 0 1 3 5a1.8 1.8 0 0 1 1.8-2h2.8a1.8 1.8 0 0 1 1.8 1.6c.1.9.3 1.7.6 2.5a1.8 1.8 0 0 1-.4 1.9L8.6 10a14.4 14.4 0 0 0 5.4 5.4l1-1a1.8 1.8 0 0 1 1.9-.4c.8.3 1.6.5 2.5.6a1.8 1.8 0 0 1 1.6 1.9z" />
        </svg>
      </span>
      <span className="flex flex-col leading-none">
        <span className="text-[15px] font-extrabold tracking-[0.18em] text-mist-50">ONECALL</span>
        {withTagline ? (
          <span className="mt-1 text-[10px] font-medium uppercase tracking-[0.14em] text-mist-500">
            Help comes to you
          </span>
        ) : null}
      </span>
    </Link>
  );
}
