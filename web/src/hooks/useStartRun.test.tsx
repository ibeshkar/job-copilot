import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { IDEMPOTENCY_HEADER, type RunOut } from "@/lib/api";
import { apiError, makeRun } from "@/test/fixtures";
import { renderHookWithProviders } from "@/test/render";

import { shouldRetryStart, useStartRun, type StartRunContext } from "./useStartRun";

async function advance(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

/** A start endpoint that answers with `answers` in order and records each key it was sent. */
function startEndpoint(answers: Array<RunOut | Error>) {
  const keys: string[] = [];
  const start = vi.fn(async (_variables: { jobId: number }, context: StartRunContext) => {
    keys.push(context.headers[IDEMPOTENCY_HEADER]);
    const answer = answers[Math.min(keys.length - 1, answers.length - 1)];
    if (answer instanceof Error) throw answer;
    return answer as RunOut;
  });
  return { start, keys };
}

describe("useStartRun", () => {
  it("sends one idempotency key per click and hands the run to onStarted", async () => {
    const { start, keys } = startEndpoint([makeRun({ id: "run-1", status: "queued" })]);
    const onStarted = vi.fn();
    const { result } = renderHookWithProviders(() => useStartRun({ start, onStarted }));

    act(() => result.current.start({ jobId: 3 }));
    await advance(0);

    expect(start).toHaveBeenCalledTimes(1);
    expect(start.mock.calls[0]?.[0]).toEqual({ jobId: 3 });
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(start.mock.calls[0]?.[1].idempotencyKey).toBe(keys[0]);
    expect(onStarted).toHaveBeenCalledTimes(1);
    expect(onStarted.mock.calls[0]?.[0]).toMatchObject({ id: "run-1", status: "queued" });
    expect(result.current.isStarting).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("reuses the same key when the request is repeated automatically", async () => {
    const { start, keys } = startEndpoint([
      apiError(0, { code: "network_error" }),
      apiError(503),
      makeRun({ id: "run-1" }),
    ]);
    const onStarted = vi.fn();
    const { result } = renderHookWithProviders(() => useStartRun({ start, onStarted }));

    act(() => result.current.start({ jobId: 3 }));
    await advance(0);
    expect(start).toHaveBeenCalledTimes(1);
    expect(result.current.isStarting).toBe(true);

    await advance(10_000);
    expect(start).toHaveBeenCalledTimes(3);
    expect(new Set(keys).size).toBe(1);
    expect(onStarted).toHaveBeenCalledTimes(1);
  });

  it("ignores a second click while the request is in flight", async () => {
    const { start } = startEndpoint([makeRun()]);
    const { result } = renderHookWithProviders(() => useStartRun({ start }));
    act(() => {
      result.current.start({ jobId: 3 });
      result.current.start({ jobId: 3 });
    });
    await advance(0);
    expect(start).toHaveBeenCalledTimes(1);
  });

  it("uses a new key for a new click", async () => {
    const { start, keys } = startEndpoint([makeRun()]);
    const { result } = renderHookWithProviders(() => useStartRun({ start }));
    act(() => result.current.start({ jobId: 3 }));
    await advance(0);
    act(() => result.current.start({ jobId: 3 }));
    await advance(0);
    expect(keys).toHaveLength(2);
    expect(keys[0]).not.toBe(keys[1]);
  });

  it("does not repeat a request the server answered (4xx, 500) and reports the error", async () => {
    const { start } = startEndpoint([
      apiError(422, { code: "invalid_input", message: "Add a CV first." }),
    ]);
    const onError = vi.fn();
    const { result } = renderHookWithProviders(() => useStartRun({ start, onError }));
    act(() => result.current.start({ jobId: 3 }));
    await advance(10_000);
    expect(start).toHaveBeenCalledTimes(1);
    expect(result.current.error?.message).toBe("Add a CV first.");
    expect(onError).toHaveBeenCalledTimes(1);

    // After a failure the user can click again.
    act(() => result.current.start({ jobId: 3 }));
    await advance(0);
    expect(start).toHaveBeenCalledTimes(2);
  });

  it("gives up after two automatic repeats", async () => {
    const { start, keys } = startEndpoint([apiError(502)]);
    const { result } = renderHookWithProviders(() => useStartRun({ start }));
    act(() => result.current.start({ jobId: 3 }));
    await advance(60_000);
    expect(start).toHaveBeenCalledTimes(3);
    expect(new Set(keys).size).toBe(1);
    expect(result.current.error?.status).toBe(502);
  });
});

describe("shouldRetryStart", () => {
  it("repeats only when no answer arrived", () => {
    expect(shouldRetryStart(0, apiError(0))).toBe(true);
    expect(shouldRetryStart(0, apiError(504))).toBe(true);
    expect(shouldRetryStart(0, apiError(500))).toBe(false);
    expect(shouldRetryStart(0, apiError(409))).toBe(false);
    expect(shouldRetryStart(2, apiError(0))).toBe(false);
    expect(shouldRetryStart(0, new Error("bug"))).toBe(false);
  });
});
