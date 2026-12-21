"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { LogoMark } from "@/components/Logo";

/** The bar above every signed-in page that is not an editor. */
export function AppBar() {
  const router = useRouter();
  const here = usePathname();
  const current = (href: string) => (here === href ? "page" : undefined);
  return (
    <header className="bar">
      <Link className="logo" href="/projects" aria-label="CloudForge">
        <LogoMark />
        <span>CloudForge</span>
      </Link>
      <nav aria-label="Main" className="mr-auto flex gap-6">
        <Link href="/projects" aria-current={current("/projects")}>
          Designs
        </Link>
        <Link href="/account" aria-current={current("/account")}>
          Account
        </Link>
      </nav>
      <button type="button" onClick={() => api.logOut().then(() => router.push("/signin"))}>
        Sign out
      </button>
    </header>
  );
}
