import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, type RunOut } from "@/lib/api";
import { apiError, makeRun, okResult } from "@/test/fixtures";
import { createTestQueryClient, renderHookWithProviders } from "@/test/render";

import { RUN_POLL_INTERVAL_MS, useRun } from "./useRun";
import { runStorageKey, useTrackedRun } from "./useTrackedRun";

type GetRun = (path: string, init: { params: { path: { run_id: string } } }) => Promise<unknown>;

/** Makes GET /runs/{id} answer with `answers` in order (the last one repeats). */
function serveRuns(answers: Array<RunOut | Error>) {
  let index = 0;
  const requestedIds: string[] = [];
  const spy = vi.spyOn(api, "GET") as unknown as { mockImplementation: (fn: GetRun) => void };
  spy.mockImplementation(async (_path, init) => {
    requestedIds.push(init.params.path.run_id);
    const answer = answers[Math.min(index, answers.length - 1)];
    index += 1;
    if (answer instanceof Error) throw answer;
    return okResult(answer);
  });
  return { requestedIds, calls: () => requestedIds.length };
}

/**
 * Moves the clock by `ms`, then by a hair more so the answer of a request that went out at
 * exactly that moment is applied before the test looks.
 */
async function advance(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
    await vi.advanceTimersByTimeAsync(1);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("useRun", () => {
  it("polls once a second while the run is active and stops when it has finished", async () => {
    const server = serveRuns([
      makeRun({ status: "queued" }),
      makeRun({ status: "running", progress: ["Reading the job posting…"] }),
      makeRun({
        status: "succeeded",
        progress: ["Read the job posting: Engineer"],
        result: { ok: 1 },
      }),
    ]);
    const onFinished = vi.fn();
    const { result } = renderHookWithProviders(() =>
      useRun<{ ok: number }>("run-1", { onFinished }),
    );

    await advance(0);
    expect(server.calls()).toBe(1);
    expect(result.current.run?.status).toBe("queued");
    expect(result.current.isActive).toBe(true);

    await advance(RUN_POLL_INTERVAL_MS);
    expect(server.calls()).toBe(2);
    expect(result.current.run?.status).toBe("running");
    expect(onFinished).not.toHaveBeenCalled();

    await advance(RUN_POLL_INTERVAL_MS);
    expect(server.calls()).toBe(3);
    expect(result.current.run?.status).toBe("succeeded");
    expect(result.current.isFinished).toBe(true);
    expect(result.current.run?.result?.ok).toBe(1);
    expect(onFinished).toHaveBeenCalledTimes(1);

    // Finished: no further request, however long the page stays open.
    await advance(RUN_POLL_INTERVAL_MS * 30);
    expect(server.calls()).toBe(3);
    expect(onFinished).toHaveBeenCalledTimes(1);
  });

  it.each(["failed", "interrupted"])("stops polling when the run is %s", async (status) => {
    const server = serveRuns([
      makeRun({ status, error_message: "Model timed out.", retryable: true }),
    ]);
    const { result } = renderHookWithProviders(() => useRun("run-1"));
    await advance(0);
    expect(result.current.run?.status).toBe(status);
    await advance(RUN_POLL_INTERVAL_MS * 10);
    expect(server.calls()).toBe(1);
  });

  it("does not ask the server without a run id, or when disabled", async () => {
    const server = serveRuns([makeRun()]);
    const none = renderHookWithProviders(() => useRun(null));
    const disabled = renderHookWithProviders(() => useRun("run-1", { enabled: false }));
    await advance(RUN_POLL_INTERVAL_MS * 3);
    expect(server.calls()).toBe(0);
    expect(none.result.current.run).toBeNull();
    expect(none.result.current.isLoading).toBe(false);
    expect(disabled.result.current.run).toBeNull();
  });

  it("shows the server-provided run at once, then keeps polling it", async () => {
    const server = serveRuns([makeRun({ status: "running", progress: ["Drafting…"] })]);
    const initialRun = makeRun({ status: "running", progress: ["Searching your documents…"] });
    const { result } = renderHookWithProviders(() => useRun("run-1", { initialRun }));
    expect(result.current.run?.progress).toEqual(["Searching your documents…"]);
    expect(result.current.isLoading).toBe(false);
    await advance(0);
    expect(server.calls()).toBe(1);
    expect(result.current.run?.progress).toEqual(["Drafting…"]);
  });

  it("stops and reports not-found when the server no longer knows the run", async () => {
    const server = serveRuns([apiError(404)]);
    const { result } = renderHookWithProviders(() => useRun("gone"));
    await advance(0);
    expect(result.current.isNotFound).toBe(true);
    expect(result.current.run).toBeNull();
    await advance(RUN_POLL_INTERVAL_MS * 10);
    expect(server.calls()).toBe(1);
  });

  it("keeps the last known state and keeps trying (less often) while polling fails", async () => {
    const server = serveRuns([
      makeRun({ status: "running", progress: ["Drafting…"] }),
      apiError(0, { code: "network_error" }),
      makeRun({ status: "succeeded" }),
    ]);
    const { result } = renderHookWithProviders(() => useRun("run-1"));
    await advance(0);
    await advance(RUN_POLL_INTERVAL_MS);
    expect(server.calls()).toBe(2);
    expect(result.current.pollError?.code).toBe("network_error");
    expect(result.current.run?.status).toBe("running");

    await advance(RUN_POLL_INTERVAL_MS);
    expect(server.calls()).toBe(2); // backing off
    await advance(RUN_POLL_INTERVAL_MS * 2);
    expect(server.calls()).toBe(3);
    expect(result.current.run?.status).toBe("succeeded");
    expect(result.current.pollError).toBeNull();
  });
});

describe("useTrackedRun", () => {
  it("remembers the started run per subject and resumes it after a reload", async () => {
    const server = serveRuns([
      makeRun({ id: "run-7", status: "running", progress: ["Drafting…"] }),
    ]);

    // First visit: the page starts a run and tracks the answer.
    const first = renderHookWithProviders(() => useTrackedRun("job:3"));
    expect(first.result.current.runId).toBeNull();
    act(() => first.result.current.track({ id: "run-7" }));
    await advance(0);
    expect(first.result.current.runId).toBe("run-7");
    expect(window.sessionStorage.getItem(runStorageKey("job:3"))).toBe("run-7");
    first.unmount();

    // Reload: new component, new query cache — only sessionStorage survives.
    const callsBefore = server.calls();
    const second = renderHookWithProviders(() => useTrackedRun("job:3"), {
      queryClient: createTestQueryClient(),
    });
    await advance(0);
    expect(second.result.current.runId).toBe("run-7");
    expect(second.result.current.run?.progress).toEqual(["Drafting…"]);
    expect(server.calls()).toBe(callsBefore + 1);
    expect(new Set(server.requestedIds)).toEqual(new Set(["run-7"]));
  });

  it("reports the end of a run started here even when it was over before the first poll", async () => {
    serveRuns([makeRun({ id: "run-9", status: "succeeded" })]);
    const onFinished = vi.fn();
    const { result } = renderHookWithProviders(() => useTrackedRun("job:5", { onFinished }));

    act(() => result.current.track({ id: "run-9" }));
    await advance(0);
    expect(result.current.run?.status).toBe("succeeded");
    expect(onFinished).toHaveBeenCalledTimes(1);

    await advance(RUN_POLL_INTERVAL_MS * 3);
    expect(onFinished).toHaveBeenCalledTimes(1); // once per run
  });

  it("does not report an old finished run that a reopened page shows", async () => {
    serveRuns([makeRun({ id: "run-8", status: "failed" })]);
    window.sessionStorage.setItem(runStorageKey("job:6"), "run-8");
    const onFinished = vi.fn();
    const { result } = renderHookWithProviders(() => useTrackedRun("job:6", { onFinished }));

    await advance(0);
    expect(result.current.run?.status).toBe("failed");
    expect(onFinished).not.toHaveBeenCalled();
  });

  it("keeps subjects apart", async () => {
    serveRuns([makeRun({ id: "run-7" })]);
    window.sessionStorage.setItem(runStorageKey("job:3"), "run-7");
    const other = renderHookWithProviders(() => useTrackedRun("job:4"));
    await advance(0);
    expect(other.result.current.runId).toBeNull();
    expect(other.result.current.run).toBeNull();
  });

  it("prefers a run the server reports as active over a saved id", async () => {
    const server = serveRuns([makeRun({ id: "run-9", status: "running" })]);
    window.sessionStorage.setItem(runStorageKey("job:3"), "run-old");
    const { result } = renderHookWithProviders(() =>
      useTrackedRun("job:3", { initialRun: makeRun({ id: "run-9", status: "running" }) }),
    );
    await advance(0);
    expect(result.current.runId).toBe("run-9");
    expect(server.requestedIds).toEqual(["run-9"]);
  });

  it("shows the server's latest finished run when nothing is saved (e.g. its error)", async () => {
    const failed = makeRun({ id: "run-5", status: "failed", error_message: "Model timed out." });
    serveRuns([failed]);
    const { result } = renderHookWithProviders(() =>
      useTrackedRun("job:3", { initialRun: failed }),
    );
    expect(result.current.runId).toBe("run-5");
    expect(result.current.run?.error_message).toBe("Model timed out.");
    await advance(0);
    expect(result.current.isActive).toBe(false);
  });

  it("forgets a saved run the server no longer knows", async () => {
    serveRuns([apiError(404)]);
    window.sessionStorage.setItem(runStorageKey("job:3"), "run-gone");
    const { result } = renderHookWithProviders(() => useTrackedRun("job:3"));
    await advance(0);
    await advance(0);
    expect(window.sessionStorage.getItem(runStorageKey("job:3"))).toBeNull();
    expect(result.current.runId).toBeNull();
  });

  it("clear() hides the run and removes the saved id", async () => {
    serveRuns([makeRun({ id: "run-7", status: "failed" })]);
    window.sessionStorage.setItem(runStorageKey("job:3"), "run-7");
    const { result } = renderHookWithProviders(() => useTrackedRun("job:3"));
    await advance(0);
    expect(result.current.run?.id).toBe("run-7");
    act(() => result.current.clear());
    expect(result.current.runId).toBeNull();
    expect(result.current.run).toBeNull();
    expect(window.sessionStorage.getItem(runStorageKey("job:3"))).toBeNull();
  });
});
