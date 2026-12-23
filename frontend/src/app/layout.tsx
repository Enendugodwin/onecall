import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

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
  themeColor: "#f4f7fd",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body className="min-h-screen">{children}</body>
    </html>
  );
}
