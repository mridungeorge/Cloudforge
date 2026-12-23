import Link from "next/link";

/** What an editor shows before its design arrives, or when it cannot be opened. */
export function LoadState({ error, back = "/projects" }: { error: string; back?: string }) {
  if (!error) {
    return (
      <p className="p-8" role="status">
        Loading the design…
      </p>
    );
  }
  return (
    <main className="page roomy">
      <h1>This design could not be opened</h1>
      <p role="alert" className="alert mt-4">
        {error}
      </p>
      <Link className="btn mt-6 inline-block" href={back}>
        Back to your designs
      </Link>
    </main>
  );
}
