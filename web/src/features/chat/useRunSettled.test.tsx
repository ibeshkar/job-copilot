import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { toRun, type RunOut } from "@/lib/api";
import { makeRun } from "@/test/fixtures";

import { useRunSettled, type UseRunSettledOptions } from "./useRunSettled";

function options(overrides: Partial<UseRunSettledOptions<unknown>>): UseRunSettledOptions<unknown> {
  return {
    run: null,
    active: false,
    known: null,
    refresh: vi.fn(async () => undefined),
    onSettled: vi.fn(),
    ...overrides,
  };
}

const finished: RunOut = makeRun({ id: "run-1", status: "succeeded" });

describe("useRunSettled", () => {
  it("does nothing while the page data already names the finished run", () => {
    const props = options({ run: toRun(finished), known: finished });
    const { result } = renderHook((p) => useRunSettled(p), { initialProps: props });
    expect(result.current).toBe(false);
    expect(props.refresh).not.toHaveBeenCalled();
  });

  it("waits while the run is active or the page data is not loaded", () => {
    const running = makeRun({ id: "run-1", status: "running" });
    const active = options({ run: toRun(running), active: true, known: running });
    expect(renderHook(() => useRunSettled(active)).result.current).toBe(false);
    const unloaded = options({ run: toRun(finished), known: undefined });
    expect(renderHook(() => useRunSettled(unloaded)).result.current).toBe(false);
    expect(active.refresh).not.toHaveBeenCalled();
    expect(unloaded.refresh).not.toHaveBeenCalled();
  });

  it("reads the page again once when a finished run is newer than the page data", async () => {
    let resolve: () => void = () => undefined;
    const refresh = vi.fn(() => new Promise<void>((done) => (resolve = done)));
    const onSettled = vi.fn();
    const stale = makeRun({ id: "run-1", status: "running" });
    const props = options({ run: toRun(finished), known: stale, refresh, onSettled });
    const { result, rerender } = renderHook((p) => useRunSettled(p), { initialProps: props });

    expect(result.current).toBe(true); // also for a run that finished before the first poll
    expect(refresh).toHaveBeenCalledTimes(1);
    rerender({ ...props });
    expect(refresh).toHaveBeenCalledTimes(1);

    await act(async () => resolve());
    await waitFor(() => expect(onSettled).toHaveBeenCalledTimes(1));
    expect(onSettled.mock.calls[0]?.[0]).toMatchObject({ id: "run-1", status: "succeeded" });
    // Even if the page data still disagrees (another tab started a newer run): no loop.
    rerender({ ...props, known: makeRun({ id: "run-9", status: "succeeded" }) });
    expect(result.current).toBe(false);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("settles even when reading the page again fails", async () => {
    const onSettled = vi.fn();
    const props = options({
      run: toRun(finished),
      known: null,
      refresh: vi.fn(async () => {
        throw new Error("offline");
      }),
      onSettled,
    });
    const { result } = renderHook(() => useRunSettled(props));
    await waitFor(() => expect(onSettled).toHaveBeenCalledTimes(1));
    expect(result.current).toBe(false);
  });
});
