import type { Metadata } from "next";
import { Figtree, JetBrains_Mono } from "next/font/google";
import type { ReactNode } from "react";
import "./globals.css";

const figtree = Figtree({ subsets: ["latin"], weight: ["400", "500", "600", "700", "800"], variable: "--font-figtree" });
const mono = JetBrains_Mono({ subsets: ["latin"], weight: ["400", "500"], variable: "--font-jetbrains" });

const site = process.env.NEXT_PUBLIC_SITE_URL ?? "https://cloudforge.georgemridun.dev";

// Pages inside the app are private and not indexed; the landing page opts back in.
export const metadata: Metadata = {
  metadataBase: new URL(site),
  title: { default: "CloudForge", template: "%s · CloudForge" },
  description: "Design, price and export cloud and AI architecture.",
  robots: { index: false, follow: false },
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-AU" className={`${figtree.variable} ${mono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
