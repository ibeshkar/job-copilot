// What: forwards one browser request for /api/... to the FastAPI backend and streams the
//       answer back.
// Why: the browser only ever talks to the web app's own origin. That keeps the session cookie
//      first-party (SameSite works, no CORS), keeps the API address out of the client bundle,
//      and lets one build run on any host: `API_ORIGIN` is read when a request arrives, not at
//      build time (a `rewrites()` entry in next.config would be frozen into the build).
// Safety: this is not an open proxy. The target host is always `API_ORIGIN` (server-side
//      configuration, never taken from the request) and the target path must be under /api/
//      after URL normalisation. Redirects from the backend are passed on, never followed.
// Used by: src/app/api/[...path]/route.ts.

export const DEFAULT_API_ORIGIN = "http://127.0.0.1:8000";
export const API_PATH_PREFIX = "/api/";
const DEFAULT_TIMEOUT_SECONDS = 120;

// Headers that describe one hop and must not be copied to the next one (RFC 9110 §7.6.1).
const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "proxy-connection",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);
// `host` is set by fetch to the backend's own host. `content-length` is handled on its own
// (see forwardedRequestHeaders); `accept-encoding` is left to fetch, which also decodes.
const REQUEST_DROP = new Set([
  ...HOP_BY_HOP,
  "host",
  "content-length",
  "accept-encoding",
  "expect",
]);
// `server` would only tell the browser what the backend is built with.
const RESPONSE_DROP = new Set([...HOP_BY_HOP, "content-length", "content-encoding", "server"]);
// Headers Next uses between its own layers; they mean nothing to the backend.
const INTERNAL_PREFIXES = ["x-middleware-", "x-nextjs-", "x-invoke-", "x-nonce"];

// API answers are data. If one is ever a document a browser would render (an HTML error page
// from something in between, the interactive API docs, an SVG), it must not run script or
// load anything with this site's cookies. These types get a locked-down policy.
const ACTIVE_DOCUMENT_TYPES = [
  "text/html",
  "application/xhtml+xml",
  "image/svg+xml",
  "text/xml",
  "application/xml",
];
export const ACTIVE_DOCUMENT_CSP = "default-src 'none'; frame-ancestors 'none'; sandbox";

export interface ProxyOptions {
  /** Backend origin, e.g. "http://api:8000". Defaults to the `API_ORIGIN` environment variable. */
  origin?: string;
  fetchImpl?: typeof fetch;
  /** How long to wait for the backend to start answering. */
  timeoutMs?: number;
}

/** The backend origin from the environment, without a trailing slash. */
export function apiOrigin(env: Record<string, string | undefined> = process.env): string {
  const value = (env.API_ORIGIN ?? "").trim() || DEFAULT_API_ORIGIN;
  const url = new URL(value);
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("API_ORIGIN must be an http(s) URL");
  }
  return url.origin;
}

function timeoutFromEnv(env: Record<string, string | undefined> = process.env): number {
  const seconds = Number(env.API_PROXY_TIMEOUT_SECONDS);
  return (Number.isFinite(seconds) && seconds > 0 ? seconds : DEFAULT_TIMEOUT_SECONDS) * 1000;
}

function errorResponse(
  status: number,
  code: string,
  message: string,
  retryable: boolean,
): Response {
  // Same shape as app/api/errors.py, so the client shows it like any other API error.
  return Response.json(
    { error: { code, message, retryable } },
    { status, headers: { "Cache-Control": "no-store" } },
  );
}

function notFound(): Response {
  return errorResponse(404, "not_found", "That address doesn't exist.", false);
}

/**
 * The backend URL for an incoming request URL, or null when the request must not be forwarded.
 * Both URLs are normalised by the URL parser first ("/api/../x" is "/x"), so the prefix check
 * sees the path the backend would see.
 */
export function targetUrl(incoming: URL, origin: string): URL | null {
  if (!incoming.pathname.startsWith(API_PATH_PREFIX)) return null;
  const target = new URL(incoming.pathname + incoming.search, origin);
  if (target.origin !== origin) return null;
  if (!target.pathname.startsWith(API_PATH_PREFIX)) return null;
  if (target.username || target.password) return null;
  return target;
}

/** Header names listed in `Connection: a, b` are hop-by-hop too. */
function connectionTokens(headers: Headers): Set<string> {
  const tokens = new Set<string>();
  for (const token of (headers.get("connection") ?? "").split(",")) {
    const name = token.trim().toLowerCase();
    if (name) tokens.add(name);
  }
  return tokens;
}

function forwardedRequestHeaders(request: Request, incoming: URL, hasBody: boolean): Headers {
  const headers = new Headers();
  const perConnection = connectionTokens(request.headers);
  for (const [name, value] of request.headers) {
    const lower = name.toLowerCase();
    if (REQUEST_DROP.has(lower) || perConnection.has(lower)) continue;
    if (INTERNAL_PREFIXES.some((prefix) => lower.startsWith(prefix))) continue;
    headers.append(name, value);
  }
  // The body is passed on byte for byte, so the length the browser declared still describes
  // it. The backend relies on it: upload endpoints refuse a request that is too large — or
  // has no declared length — before reading the body. Without a declared length the body is
  // sent chunked. (The HTTP client fails the request if the stream does not match the length.)
  const declaredLength = request.headers.get("content-length")?.trim() ?? "";
  if (hasBody && /^\d+$/.test(declaredLength)) headers.set("content-length", declaredLength);
  // Tell the backend which public host and scheme the browser used (for links it builds).
  // Next already fills these from the connection when no proxy in front set them. A client
  // can send its own values when nothing in front overwrites them — the reverse proxy of the
  // reference deployment does; the backend must not use them for access decisions.
  if (!headers.has("x-forwarded-host")) headers.set("x-forwarded-host", incoming.host);
  if (!headers.has("x-forwarded-proto")) {
    headers.set("x-forwarded-proto", incoming.protocol.replace(":", ""));
  }
  return headers;
}

function isActiveDocument(contentType: string | null): boolean {
  const type = (contentType ?? "").split(";", 1)[0]?.trim().toLowerCase() ?? "";
  return ACTIVE_DOCUMENT_TYPES.includes(type);
}

function forwardedResponseHeaders(upstream: Response): Headers {
  const headers = new Headers();
  const perConnection = connectionTokens(upstream.headers);
  // Iterating yields each Set-Cookie on its own, so `append` keeps them separate.
  for (const [name, value] of upstream.headers) {
    const lower = name.toLowerCase();
    if (RESPONSE_DROP.has(lower) || perConnection.has(lower)) continue;
    headers.append(name, value);
  }
  const contentType = upstream.headers.get("content-type");
  // Tell compressing proxies in front not to buffer a stream (chat tokens, progress events).
  if ((contentType ?? "").startsWith("text/event-stream")) {
    headers.set("Cache-Control", "no-cache, no-transform");
    headers.set("X-Accel-Buffering", "no");
  }
  if (isActiveDocument(contentType)) {
    headers.set("Content-Security-Policy", ACTIVE_DOCUMENT_CSP);
  }
  headers.set("X-Content-Type-Options", "nosniff");
  return headers;
}

/**
 * Forwards `request` (whose path must start with /api/) to the backend.
 *
 * Never throws: an unreachable backend answers 502, a backend that does not start answering
 * in time answers 504, both in the API's error shape with `retryable: true`.
 */
export async function forwardToApi(
  request: Request,
  options: ProxyOptions = {},
): Promise<Response> {
  const incoming = new URL(request.url);

  let origin: string;
  try {
    origin = options.origin ? apiOrigin({ API_ORIGIN: options.origin }) : apiOrigin();
  } catch {
    console.error("API proxy: API_ORIGIN is not a valid http(s) URL");
    return errorResponse(502, "api_unreachable", "The server isn't set up correctly.", false);
  }
  const target = targetUrl(incoming, origin);
  if (target === null) return notFound();

  const doFetch = options.fetchImpl ?? fetch;
  const hasBody = request.method !== "GET" && request.method !== "HEAD" && request.body !== null;

  // The timeout covers "until the backend starts answering", not the whole (maybe streamed)
  // body. A browser that goes away cancels the backend request too.
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, options.timeoutMs ?? timeoutFromEnv());
  const onClientAbort = (): void => controller.abort();
  if (request.signal.aborted) controller.abort();
  request.signal.addEventListener("abort", onClientAbort, { once: true });

  try {
    const init: RequestInit & { duplex?: "half" } = {
      method: request.method,
      headers: forwardedRequestHeaders(request, incoming, hasBody),
      // Never follow a redirect on the server: the browser gets it and decides.
      redirect: "manual",
      cache: "no-store",
      signal: controller.signal,
    };
    if (hasBody) {
      init.body = request.body;
      init.duplex = "half"; // stream uploads instead of buffering them in memory
    }
    const upstream = await doFetch(target, init);
    const bodyless =
      upstream.status === 204 || upstream.status === 304 || request.method === "HEAD";
    return new Response(bodyless ? null : upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: forwardedResponseHeaders(upstream),
    });
  } catch (error) {
    if (timedOut) {
      console.error("API proxy: the backend did not answer in time");
      return errorResponse(
        504,
        "api_timeout",
        "The server took too long to answer. Please try again.",
        true,
      );
    }
    if (request.signal.aborted) {
      // The browser went away; nobody reads this answer.
      return new Response(null, { status: 499 });
    }
    // Log the kind of failure only — never the URL (it can carry an OAuth code) or the body.
    console.error(
      "API proxy: the backend is unreachable",
      error instanceof Error ? error.name : "",
    );
    return errorResponse(
      502,
      "api_unreachable",
      "The server can't be reached right now. Please try again in a moment.",
      true,
    );
  } finally {
    clearTimeout(timer);
    request.signal.removeEventListener("abort", onClientAbort);
  }
}
