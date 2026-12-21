import Link from "next/link";
import type { ReactNode } from "react";
import { LogoMark } from "@/components/Logo";
import { MetroMap } from "@/components/MetroMap";

/** Sign in and reset: the form on the left, a design drawn by CloudForge on the right. */
export function AuthPage({ children }: { children: ReactNode }) {
  return (
    <div className="auth roomy">
      <div className="auth-form">
        <Link className="logo" href="/" aria-label="CloudForge home">
          <LogoMark />
          CloudForge
        </Link>
        <main>{children}</main>
      </div>
      <div className="auth-map">
        <MetroMap />
      </div>
    </div>
  );
}
