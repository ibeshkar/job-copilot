// What: the one error type the web app handles — `ApiError` — and how to build it from an API
//       response (`{"error": {"code", "message", "fields"?, "retryable"}}`, app/api/errors.py),
//       a network failure, or anything else that was thrown.
// Why: components show `message` beside the step that failed, mark form inputs from `fields`,
//      and offer Retry only when `retryable` is true. No stack trace or library text reaches
//      the user.
// Used by: src/lib/api/client.ts, <ErrorAlert>, forms.

export interface ApiErrorInit {
  code: string;
  message: string;
  status: number;
  fields?: Record<string, string>;
  retryable?: boolean;
}

export class ApiError extends Error {
  /** Stable machine-readable code, e.g. "invalid_input", "not_found", "network_error". */
  readonly code: string;
  /** HTTP status; 0 when no response arrived. */
  readonly status: number;
  /** Field name to message, for form inputs. Empty when the error is not about a field. */
  readonly fields: Readonly<Record<string, string>>;
  /** True when trying the same action again can help. */
  readonly retryable: boolean;

  constructor(init: ApiErrorInit) {
    super(init.message);
    this.name = "ApiError";
    this.code = init.code;
    this.status = init.status;
    this.fields = Object.freeze({ ...(init.fields ?? {}) });
    this.retryable = init.retryable ?? false;
  }

  get hasFieldErrors(): boolean {
    return Object.keys(this.fields).length > 0;
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNotFound(): boolean {
    return this.status === 404;
  }

  /** True for 4xx answers: the request itself was wrong, repeating it unchanged cannot help. */
  get isClientError(): boolean {
    return this.status >= 400 && this.status < 500;
  }
}

export const GENERIC_MESSAGE = "Something went wrong. Please try again.";
export const NETWORK_MESSAGE = "The server can't be reached. Check your connection and try again.";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringFields(value: unknown): Record<string, string> | undefined {
  if (!isRecord(value)) return undefined;
  const fields: Record<string, string> = {};
  for (const [key, message] of Object.entries(value)) {
    if (typeof message === "string" && message) fields[key] = message;
  }
  return fields;
}

const STATUS_FALLBACK: Record<number, { code: string; message: string; retryable: boolean }> = {
  401: { code: "not_authenticated", message: "Please sign in to continue.", retryable: false },
  403: { code: "forbidden", message: "You can't do that.", retryable: false },
  404: { code: "not_found", message: "That item no longer exists.", retryable: false },
  413: { code: "payload_too_large", message: "That file is too large.", retryable: false },
  429: {
    code: "rate_limited",
    message: "Too many requests. Please wait a moment and try again.",
    retryable: true,
  },
  502: { code: "api_unreachable", message: NETWORK_MESSAGE, retryable: true },
  503: { code: "api_unreachable", message: NETWORK_MESSAGE, retryable: true },
  504: { code: "api_unreachable", message: NETWORK_MESSAGE, retryable: true },
};

/** Builds an `ApiError` from a response status and its parsed JSON body (or `null`). */
export function apiErrorFromBody(status: number, body: unknown): ApiError {
  const detail = isRecord(body) && isRecord(body.error) ? body.error : null;
  const fallback = STATUS_FALLBACK[status] ?? {
    code: status >= 500 ? "internal_error" : "http_error",
    message: GENERIC_MESSAGE,
    retryable: status >= 500,
  };
  if (detail === null) {
    return new ApiError({ ...fallback, status });
  }
  return new ApiError({
    code: typeof detail.code === "string" && detail.code ? detail.code : fallback.code,
    message:
      typeof detail.message === "string" && detail.message ? detail.message : fallback.message,
    status,
    fields: stringFields(detail.fields),
    retryable: typeof detail.retryable === "boolean" ? detail.retryable : fallback.retryable,
  });
}

/** Reads a failed `Response` (any content type) into an `ApiError`. Never throws. */
export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.clone().json();
  } catch {
    body = null;
  }
  return apiErrorFromBody(response.status, body);
}

/** The error for "no response arrived" (offline, DNS, connection reset, aborted). */
export function networkError(): ApiError {
  return new ApiError({
    code: "network_error",
    message: NETWORK_MESSAGE,
    status: 0,
    retryable: true,
  });
}

/** Turns anything that was thrown into an `ApiError` with a message that is safe to show. */
export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  if (error instanceof TypeError) return networkError();
  if (error instanceof DOMException && error.name === "AbortError") return networkError();
  return new ApiError({ code: "unexpected_error", message: GENERIC_MESSAGE, status: 0 });
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}
