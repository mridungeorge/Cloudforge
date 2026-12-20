import type { Metadata } from "next";
import { Figtree, JetBrains_Mono } from "next/font/google";
import Landing from "@/components/Landing";
import "./landing.css";

const figtree = Figtree({ subsets: ["latin"], weight: ["400", "500", "600", "700", "800"], variable: "--font-figtree" });
const mono = JetBrains_Mono({ subsets: ["latin"], weight: ["400", "500"], variable: "--font-mono" });

export const metadata: Metadata = {
  title: "CloudForge: design, price and export cloud and AI architecture",
  description:
    "Describe a system and get a cloud design priced on AWS, Azure and Google Cloud, checked against your uptime target, and exported as validated Terraform and Ansible. Design AI systems the same way: priced per platform, reviewed, and exported as a starter project.",
};

export default function Home() {
  return (
    <div className={`${figtree.variable} ${mono.variable}`} style={{ minHeight: "100%" }}>
      <Landing />
    </div>
  );
}
