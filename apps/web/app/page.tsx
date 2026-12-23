import type { Metadata } from "next";
import Landing from "@/components/Landing";
import "./landing.css";

const title = "CloudForge: design, price and export cloud and AI architecture";
const description =
  "Describe a system and get a cloud design priced on AWS, Azure and Google Cloud, checked against your uptime target, and exported as validated Terraform and Ansible. Design AI systems the same way: priced per platform, reviewed, and exported as a starter project.";

export const metadata: Metadata = {
  title: { absolute: title },
  description,
  alternates: { canonical: "/" },
  robots: { index: true, follow: true },
  openGraph: { type: "website", siteName: "CloudForge", title, description, url: "/", locale: "en_AU" },
  twitter: { card: "summary", title, description },
};

export default function Home() {
  return <Landing />;
}
