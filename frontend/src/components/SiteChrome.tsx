import Link from "next/link";
import { Brand } from "./Brand";

export function SiteHeader() {
  return (
    <header className="tw-topbar">
      <div className="container-page flex h-16 items-center justify-between gap-4">
        <Brand />
        <nav className="hidden items-center gap-7 text-sm font-medium text-mist-400 md:flex" aria-label="Primary">
          <Link className="transition-colors hover:text-mist-50" href="/demo">
            Interactive demo
          </Link>
          <a className="transition-colors hover:text-mist-50" href="/#how">
            How it works
          </a>
          <a className="transition-colors hover:text-mist-50" href="/#services">
            Services
          </a>
          <a className="transition-colors hover:text-mist-50" href="/#trust">
            Trust &amp; safety
          </a>
        </nav>
        <div className="flex items-center gap-2.5">
          <Link href="/provider" className="btn-ghost btn-sm">
            Provider portal
          </Link>
          <Link href="/ops" className="btn-primary btn-sm">
            Operations
          </Link>
        </div>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="mt-24 border-t border-white/[0.07] py-10">
      <div className="container-page flex flex-col gap-6 sm:flex-row sm:items-start sm:justify-between">
        <div className="max-w-sm space-y-3">
          <Brand />
          <p className="muted">
            One Number. One Call. Help Comes to You. ONECALL finds, contacts and coordinates the right
            local service from a single natural conversation.
          </p>
        </div>
        <div className="flex flex-wrap gap-x-10 gap-y-4 text-sm text-mist-400">
          <div className="space-y-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-mist-500">Product</p>
            <p>
              <Link className="hover:text-mist-100" href="/demo">
                Interactive demo
              </Link>
            </p>
            <p>
              <a className="hover:text-mist-100" href="/#how">
                How it works
              </a>
            </p>
            <p>
              <a className="hover:text-mist-100" href="/#services">
                Services
              </a>
            </p>
          </div>
          <div className="space-y-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-mist-500">Portals</p>
            <p>
              <Link className="hover:text-mist-100" href="/provider">
                Provider portal
              </Link>
            </p>
            <p>
              <Link className="hover:text-mist-100" href="/ops">
                Operations dashboard
              </Link>
            </p>
          </div>
        </div>
      </div>
      <div className="container-page mt-8 space-y-1 border-t border-white/[0.06] pt-6 text-xs leading-relaxed text-mist-500">
        <p>
          ONECALL · Twilio Voice AI Hackathon — Track 1: Voice AI Agent. Emergency escalation in this
          demo is simulated. <strong className="font-medium text-mist-400">In a real emergency, call 112.</strong>
        </p>
        <p>
          All providers, prices and arrival estimates shown in this environment are demonstration
          data. No real-world partnership is implied.
        </p>
      </div>
    </footer>
  );
}
