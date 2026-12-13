// What: builds the Content-Security-Policy header for one page response.
// Why: scripts run only from this origin and only with the per-request nonce that Next puts on
//      its own inline bootstrap scripts — injected markup cannot run script. Nothing loads from
//      another origin (no CDN, no analytics) except company logo images from Logo.dev
//      (img-src only; the app asks for them only when a key is set, the server is online and
//      the user has not turned logos off: src/lib/logos.ts), and the app cannot be framed.
//      Styles allow inline: Mantine sets CSS variables through `style` attributes, which a
//      nonce cannot cover. Inline styles cannot execute code.
//      `upgrade-insecure-requests` is left out on purpose: the reference deployment may be
//      reached over plain http on a LAN/localhost; HTTPS and HSTS belong to the reverse proxy.
// Used by: src/proxy.ts.

import { LOGO_HOST } from "@/lib/logos";

export interface CspOptions {
  nonce: string;
  /** Development needs `eval` (React debugging) and the hot-reload websocket. */
  isDevelopment: boolean;
}

export function buildCsp({ nonce, isDevelopment }: CspOptions): string {
  const directives: Array<[string, string[]]> = [
    ["default-src", ["'self'"]],
    [
      "script-src",
      [
        "'self'",
        `'nonce-${nonce}'`,
        "'strict-dynamic'",
        ...(isDevelopment ? ["'unsafe-eval'"] : []),
      ],
    ],
    ["style-src", ["'self'", "'unsafe-inline'"]],
    ["img-src", ["'self'", "data:", "blob:", LOGO_HOST]],
    ["font-src", ["'self'"]],
    ["connect-src", ["'self'", ...(isDevelopment ? ["ws:", "wss:"] : [])]],
    // Same-origin and blob: frames only, for previewing an exported PDF.
    ["frame-src", ["'self'", "blob:"]],
    ["worker-src", ["'self'", "blob:"]],
    ["media-src", ["'self'"]],
    ["manifest-src", ["'self'"]],
    ["object-src", ["'none'"]],
    ["base-uri", ["'self'"]],
    ["form-action", ["'self'"]],
    ["frame-ancestors", ["'none'"]],
  ];
  return directives.map(([name, values]) => `${name} ${values.join(" ")}`).join("; ");
}

/** A fresh, unguessable nonce for one response. */
export function createNonce(): string {
  return Buffer.from(crypto.randomUUID()).toString("base64");
}
