import type { Metadata } from "next";
import { OpsDashboard } from "@/components/OpsDashboard";

export const metadata: Metadata = {
  title: "Operations dashboard",
  description: "Monitor ONECALL calls, bookings, provider offers, emergency incidents and audit history.",
};

export default function OpsPage() {
  return <OpsDashboard />;
}
