import type { Metadata } from "next";
import { Figtree, JetBrains_Mono } from "next/font/google";
import type { ReactNode } from "react";
import "./globals.css";

const figtree = Figtree({ subsets: ["latin"], weight: ["400", "500", "600", "700", "800"], variable: "--font-figtree" });
const mono = JetBrains_Mono({ subsets: ["latin"], weight: ["400", "500"], variable: "--font-jetbrains" });

export const metadata: Metadata = { title: "CloudForge", description: "Architecture designer" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-AU" className={`${figtree.variable} ${mono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
