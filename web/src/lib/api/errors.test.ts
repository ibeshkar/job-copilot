import { describe, expect, it } from "vitest";

import {
  ApiError,
  GENERIC_MESSAGE,
  NETWORK_MESSAGE,
  apiErrorFromBody,
  apiErrorFromResponse,
  isRunActive,
  shouldRetryQuery,
  toApiError,
  toRun,
} from "@/lib/api";
import { makeRun } from "@/test/fixtures";

describe("apiErrorFromBody", () => {
  it("reads code, message, fields and retryable", () => {
    const error = apiErrorFromBody(409, {
      error: {
        code: "conflict",
        message: "Already running.",
        retryable: true,
        fields: { a: "b", n: 3 },
      },
    });
    expect(error).toMatchObject({
      code: "conflict",
      message: "Already running.",
      status: 409,
      retryable: true,
    });
    // Non-text field messages are ignored rather than shown as "3".
    expect(error.fields).toEqual({ a: "b" });
  });

  it.each([
    [401, "not_authenticated", false],
    [404, "not_found", false],
    [413, "payload_too_large", false],
    [429, "rate_limited", true],
    [503, "api_unreachable", true],
    [500, "internal_error", true],
    [418, "http_error", false],
  ])("falls back by status %i when the body is not the API shape", (status, code, retryable) => {
    const error = apiErrorFromBody(status, "<html>");
    expect(error.code).toBe(code);
    expect(error.retryable).toBe(retryable);
    expect(error.message.length).toBeGreaterThan(5);
  });

  it("never shows an empty message", () => {
    expect(apiErrorFromBody(400, { error: { code: "", message: "" } }).message).toBe(
      GENERIC_MESSAGE,
    );
  });
});

describe("apiErrorFromResponse", () => {
  it("does not throw on a body that is not JSON", async () => {
    const error = await apiErrorFromResponse(new Response("oops", { status: 500 }));
    expect(error.code).toBe("internal_error");
  });
});

describe("toApiError", () => {
  it("keeps an ApiError and hides everything else behind a safe message", () => {
    const original = new ApiError({ code: "x", message: "m", status: 400 });
    expect(toApiError(original)).toBe(original);
    expect(toApiError(new TypeError("Failed to fetch")).message).toBe(NETWORK_MESSAGE);
    const unknown = toApiError(new Error("SELECT * FROM users failed at line 3"));
    expect(unknown.message).toBe(GENERIC_MESSAGE);
    expect(unknown.retryable).toBe(false);
  });
});

describe("shouldRetryQuery", () => {
  const error = (status: number) => new ApiError({ code: "c", message: "m", status });

  it("never retries a 4xx answer", () => {
    for (const status of [400, 401, 403, 404, 409, 422, 429]) {
      expect(shouldRetryQuery(0, error(status)), String(status)).toBe(false);
    }
  });

  it("retries network failures and 5xx at most twice", () => {
    expect(shouldRetryQuery(0, error(0))).toBe(true);
    expect(shouldRetryQuery(1, error(503))).toBe(true);
    expect(shouldRetryQuery(2, error(503))).toBe(false);
  });

  it("does not retry errors it does not know", () => {
    expect(shouldRetryQuery(0, new Error("bug"))).toBe(false);
  });
});

describe("toRun", () => {
  it("narrows a known status", () => {
    const run = toRun<{ score: number }>(makeRun({ status: "succeeded", result: { score: 4 } }));
    expect(run.status).toBe("succeeded");
    expect(run.result?.score).toBe(4);
    expect(isRunActive(run)).toBe(false);
  });

  it("shows an unknown status as a retryable failure instead of polling forever", () => {
    const run = toRun(makeRun({ status: "paused_by_future_version" }));
    expect(run.status).toBe("failed");
    expect(run.retryable).toBe(true);
    expect(run.error_message).toBeTruthy();
    expect(isRunActive(run)).toBe(false);
  });

  it("knows which statuses are still working", () => {
    expect(isRunActive({ status: "queued" })).toBe(true);
    expect(isRunActive({ status: "running" })).toBe(true);
    expect(isRunActive({ status: "interrupted" })).toBe(false);
    expect(isRunActive(null)).toBe(false);
  });
});
