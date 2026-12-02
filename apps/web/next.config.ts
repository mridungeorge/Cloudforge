import type { NextConfig } from "next";

const api = process.env.CLOUDFORGE_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // The browser only ever talks to this origin; the API needs no CORS.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/:path*` }];
  },
};

export default config;
