// What: Next.js build and server configuration.
// Why: one self-contained server build (`output: "standalone"`) for the Docker image, and the
//      security headers that do not change per request. The per-request Content-Security-Policy
//      (it carries a nonce) is set in src/proxy.ts. The same-origin API route lives in
//      src/app/api/[...path]/route.ts — NOT in `rewrites()` here: Next freezes rewrites into
//      .next/routes-manifest.json at build time, so an `API_ORIGIN` set when the server starts
//      would be ignored.
import type { NextConfig } from "next";

const staticSecurityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
  },
];

const nextConfig: NextConfig = {
  output: "standalone",
  // The repository root has no package.json; keep file tracing and Turbopack inside web/.
  outputFileTracingRoot: __dirname,
  turbopack: { root: __dirname },
  reactStrictMode: true,
  poweredByHeader: false,
  experimental: {
    optimizePackageImports: ["@mantine/core", "@mantine/hooks", "@tabler/icons-react"],
  },
  async headers() {
    return [{ source: "/:path*", headers: staticSecurityHeaders }];
  },
};

export default nextConfig;
