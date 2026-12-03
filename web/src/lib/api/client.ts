// What: the single typed API client. Every request from the browser goes through it.
// Why: it always (1) talks to the app's own origin — /api/... is forwarded to FastAPI by the
//      Next server, so no API address or secret is in the bundle; (2) sends the session cookie
//      (`credentials: "same-origin"`) and the CSRF header the API requires on changing
//      requests; (3) turns every failure into an `ApiError`; (4) sends a signed-out user to
//      the sign-in page on 401.
// Used by: everything under src/ (import from "@/lib/api").

import createClient, { type Middleware } from "openapi-fetch";

import { isPublicPath, loginUrl } from "@/lib/routes";

import { ApiError, apiErrorFromResponse, networkError, toApiError } from "./errors";
import type { paths } from "./schema";

export const CSRF_HEADER = "X-Requested-With";
export const CSRF_VALUE = "jobcopilot";
export const IDEMPOTENCY_HEADER = "Idempotency-Key";

type UnauthorizedHandler = (error: ApiError) => void;

/**
 * Where a 401 sends the browser: the sign-in page, with the current page as the place to come
 * back to. `null` on the sign-in pages themselves — there a 401 is the expected answer
 * ("nobody is signed in", or wrong credentials), and redirecting would loop.
 * `loginUrl` only ever produces a path on this site.
 */
export function unauthorizedRedirectTarget(
  location: Pick<Location, "pathname" | "search">,
): string | null {
  if (isPublicPath(location.pathname)) return null;
  return loginUrl(location.pathname + location.search);
}

function defaultUnauthorizedHandler(): void {
  if (typeof window === "undefined") return;
  const target = unauthorizedRedirectTarget(window.location);
  if (target !== null) window.location.replace(target);
}

let unauthorizedHandler: UnauthorizedHandler = defaultUnauthorizedHandler;

/**
 * Replaces what happens when the API answers 401 (the default is a full-page redirect to
 * /login). The app's provider installs a client-side navigation instead.
 * Returns a function that restores the previous handler.
 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler): () => void {
  const previous = unauthorizedHandler;
  unauthorizedHandler = handler;
  return () => {
    unauthorizedHandler = previous;
  };
}

const errorMiddleware: Middleware = {
  async onResponse({ response }) {
    if (response.ok) return undefined;
    const error = await apiErrorFromResponse(response);
    if (error.isUnauthorized) unauthorizedHandler(error);
    throw error;
  },
  onError({ error }) {
    // fetch() itself failed: offline, connection refused, aborted.
    return error instanceof ApiError ? error : networkError();
  },
};

export interface ApiClientOptions {
  /** Replaces the global `fetch` (tests). */
  fetch?: (input: Request) => Promise<Response>;
  /**
   * Tests only: Node cannot build a Request from a relative URL. The app always uses "" —
   * requests go to the page's own origin.
   */
  baseUrl?: string;
}

/** Builds a client. The app uses the shared `api` instance; tests pass their own `fetch`. */
export function createApiClient(options: ApiClientOptions = {}) {
  const client = createClient<paths>({
    baseUrl: options.baseUrl ?? "",
    credentials: "same-origin",
    headers: { [CSRF_HEADER]: CSRF_VALUE, Accept: "application/json" },
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  client.use(errorMiddleware);
  return client;
}

export type ApiClient = ReturnType<typeof createApiClient>;

/**
 * The shared client. Failures are thrown as `ApiError`, so the `error` half of openapi-fetch's
 * result is never set — pass the result through `unwrap()` to get typed data:
 *
 *   const user = unwrap(await api.GET("/api/v1/auth/me"));
 */
export const api: ApiClient = createApiClient();

/** Returns the `data` of a successful call. Use it for every call that answers with a body. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined) throw toApiError(result.error);
  if (result.data === undefined) {
    throw new ApiError({
      code: "empty_response",
      message: "The server sent an empty answer. Please try again.",
      status: result.response.status,
      retryable: true,
    });
  }
  return result.data;
}

/** Header for starting a background run: the same key returns the same run (no double start). */
export function idempotencyHeader(key: string): Record<typeof IDEMPOTENCY_HEADER, string> {
  return { [IDEMPOTENCY_HEADER]: key };
}
