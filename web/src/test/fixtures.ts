// What: small builders for API objects used in tests.

import { ApiError, type RunOut } from "@/lib/api";

/** A run as the API reports it. Override only what the test is about. */
export function makeRun(overrides: Partial<RunOut> = {}): RunOut {
  return {
    id: "run-1",
    kind: "fit_analysis",
    subject: "job:3",
    status: "running",
    progress: [],
    result: null,
    error_code: null,
    error_message: null,
    retryable: false,
    created_at: "2026-01-01T10:00:00Z",
    finished_at: null,
    deduplicated: false,
    ...overrides,
  };
}

/** The shape openapi-fetch resolves with for a successful call. */
export function okResult<T>(data: T, status = 200): { data: T; response: Response } {
  return { data, response: new Response(null, { status: status === 200 ? 200 : status }) };
}

export function apiError(
  status: number,
  overrides: Partial<ConstructorParameters<typeof ApiError>[0]> = {},
): ApiError {
  return new ApiError({
    code: status === 404 ? "not_found" : "http_error",
    message: "Something went wrong.",
    status,
    retryable: status >= 500 || status === 0,
    ...overrides,
  });
}
