import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "ONECALL — One Number. One Call. Help Comes to You.",
    template: "%s · ONECALL",
  },
  description:
    "ONECALL is a voice AI service dispatcher. Call one number, describe what you need, approve the quote, and a local provider accepts the job.",
  applicationName: "ONECALL",
};

export const viewport: Viewport = {
  themeColor: "#04070f",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">{children}</body>
    </html>
  );
}
