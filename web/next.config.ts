import type { NextConfig } from "next";

// The browser only talks to this server; API calls are passed on, so the session cookie stays first-party.
// Compression is off because it would hold back live updates.
const config: NextConfig = {
  output: "standalone",
  compress: false,
  poweredByHeader: false,
  rewrites: async () => [
    { source: "/api/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/api/:path*` },
  ],
};
export default config;
