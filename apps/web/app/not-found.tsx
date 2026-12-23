import Link from "next/link";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="page roomy">
      <h1>Page not found</h1>
      <p className="mt-2 text-slate-600">
        There is nothing at this address. It may have moved, or the link may be incomplete.
      </p>
      <p className="mt-6 flex flex-wrap gap-3">
        <Link className="btn-primary" href="/projects">
          Your designs
        </Link>
        <Link className="btn" href="/">
          Home
        </Link>
      </p>
    </main>
  );
}
