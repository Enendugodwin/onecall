import type { Metadata } from "next";
import { CallerTracking } from "@/components/CallerTracking";

export const metadata: Metadata = {
  title: "Track your request",
  description: "Track an ONECALL service request: provider, quote and live status.",
};

export default async function TrackPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CallerTracking bookingId={id} />;
}
