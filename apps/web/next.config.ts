import type { NextConfig } from "next";

const api = process.env.CLOUDFORGE_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // A self-contained server for the container image (deploy/gcp); Vercel builds without it.
  output: process.env.CLOUDFORGE_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  // No other site may frame CloudForge: the account and members pages hold one-click destructive
  // buttons. Scripts are not restricted here, because Next's inline start-up scripts would need a
  // nonce on every request, which would stop the landing page being served from cache.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'",
          },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
        ],
      },
    ];
  },
  // The browser only ever talks to this origin; the API needs no CORS.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/:path*` }];
  },
};

export default config;
