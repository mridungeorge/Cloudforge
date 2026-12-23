"use client";

/** The root layout itself failed, so this page brings its own html and plain styles. */
export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en-AU">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: "4rem auto", maxWidth: "36rem", padding: "0 1rem" }}>
        <h1>CloudForge could not load</h1>
        <p>Your designs are saved on the server, so nothing was lost.</p>
        <p style={{ display: "flex", gap: "1rem" }}>
          <button type="button" onClick={reset}>
            Try again
          </button>
          <a href="/projects">Back to your designs</a>
        </p>
      </body>
    </html>
  );
}
