"use client";

import Link from "next/link";

/** A page that threw while showing. The layout stays; this replaces only the page. */
export default function PageError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main className="page roomy">
      <h1>Something went wrong on this page</h1>
      <p className="mt-2 text-slate-600">
        Your designs are saved on the server, so nothing was lost. Try again, or go back to your designs.
      </p>
      <p className="mt-6 flex flex-wrap gap-3">
        <button type="button" className="btn-primary" onClick={reset}>
          Try again
        </button>
        <Link className="btn" href="/projects">
          Back to your designs
        </Link>
      </p>
    </main>
  );
}
