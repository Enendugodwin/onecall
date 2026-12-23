import type { Metadata } from "next";
import { DemoConsole } from "@/components/DemoConsole";

export const metadata: Metadata = {
  title: "Interactive demo",
  description:
    "Try ONECALL without a phone call: guided scenarios and an in-browser call simulator that drive the real backend.",
};

export default function DemoPage() {
  return <DemoConsole />;
}
