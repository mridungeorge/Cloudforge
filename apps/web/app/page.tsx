import type { Metadata } from "next";
import Landing from "@/components/Landing";
import "./landing.css";

export const metadata: Metadata = {
  title: "CloudForge: design, price and export cloud and AI architecture",
  description:
    "Describe a system and get a cloud design priced on AWS, Azure and Google Cloud, checked against your uptime target, and exported as validated Terraform and Ansible. Design AI systems the same way: priced per platform, reviewed, and exported as a starter project.",
};

export default function Home() {
  return <Landing />;
}
