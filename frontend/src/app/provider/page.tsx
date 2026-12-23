import type { Metadata } from "next";
import { ProviderPortal } from "@/components/ProviderPortal";

export const metadata: Metadata = {
  title: "Provider portal",
  description: "Sign in to accept ONECALL job offers, set an ETA and update job status.",
};

export default function ProviderPage() {
  return <ProviderPortal />;
}
