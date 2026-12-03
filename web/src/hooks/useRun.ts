// What: follows one background run by polling GET /api/v1/runs/{id}.
// Why: long actions (fit analysis, drafting, sync, …) answer at once with a run id. The page
//      polls once a second while the run is queued or running and stops when it has finished.
//      Window focus does not trigger an extra request; the interval alone drives polling.
// Used by: useTrackedRun (the hook pages normally use), <RunProgress>.

"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { ApiError, api, isRunActive, queryKeys, toApiError, toRun, unwrap } from "@/lib/api";
import type { Run, RunOut } from "@/lib/api";

export const RUN_POLL_INTERVAL_MS = 1000;
/** While polling fails (network trouble), ask less often. */
const ERROR_BACKOFF_FACTOR = 3;

export interface UseRunOptions<TResult = unknown> {
  /**
   * The run as the server already reported it (e.g. inside the page's own data). Shown at
   * once, so a reopened page displays progress without waiting for the first poll. Ignored
   * when its id differs from `runId`.
   */
  initialRun?: RunOut | Run<TResult> | null;
  /** Poll interval while the run is active. Default 1000 ms. */
  intervalMs?: number;
  /** Set false to pause (default true). */
  enabled?: boolean;
  /**
   * Called once when the run is seen to go from active to finished (succeeded, failed or
   * interrupted) while this component is mounted. Typical use: invalidate the page's query.
   * Also called when the run with id `startedHere` is first seen already finished (a quick
   * run can end before the first poll); an old run a reopened page shows is not reported.
   */
  onFinished?: (run: Run<TResult>) => void;
  /** The id of a run this component started itself (useTrackedRun sets it on `track`). */
  startedHere?: string | null;
}

export interface UseRunResult<TResult = unknown> {
  /** The latest known state, or null before the first answer / without a run id. */
  run: Run<TResult> | null;
  /** True while the server is still working (queued or running). */
  isActive: boolean;
  /** True once the run succeeded, failed or was interrupted. */
  isFinished: boolean;
  /** True while the first answer is on its way. */
  isLoading: boolean;
  /** The last polling failure, if any. The last known `run` stays available. */
  pollError: ApiError | null;
  /** True when the server no longer knows this run (deleted, or another account's). */
  isNotFound: boolean;
  refetch: () => void;
}

export function useRun<TResult = unknown>(
  runId: string | null | undefined,
  options: UseRunOptions<TResult> = {},
): UseRunResult<TResult> {
  const {
    initialRun,
    intervalMs = RUN_POLL_INTERVAL_MS,
    enabled = true,
    onFinished,
    startedHere = null,
  } = options;
  const id = runId ?? null;

  const query = useQuery<Run<TResult>, ApiError>({
    queryKey: queryKeys.run(id ?? "none"),
    enabled: enabled && id !== null,
    queryFn: async ({ signal }) => {
      try {
        const result = await api.GET("/api/v1/runs/{run_id}", {
          params: { path: { run_id: id ?? "" } },
          signal,
        });
        return toRun<TResult>(unwrap(result));
      } catch (error) {
        throw toApiError(error);
      }
    },
    initialData:
      initialRun && id !== null && initialRun.id === id
        ? () => toRun<TResult>(initialRun as RunOut)
        : undefined,
    staleTime: 0,
    // The interval is the retry: one failed poll is followed by the next one.
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: true,
    refetchInterval: (current) => {
      const { data, error } = current.state;
      if (error instanceof ApiError && error.isClientError) return false;
      if (!data) return error ? intervalMs * ERROR_BACKOFF_FACTOR : false;
      if (!isRunActive(data)) return false;
      return error ? intervalMs * ERROR_BACKOFF_FACTOR : intervalMs;
    },
  });

  const run = id !== null ? (query.data ?? null) : null;
  const isActive = isRunActive(run);

  // Report the active -> finished transition exactly once per run.
  const lastSeen = useRef<{ id: string; active: boolean } | null>(null);
  const onFinishedRef = useRef(onFinished);
  useEffect(() => {
    onFinishedRef.current = onFinished;
  }, [onFinished]);
  useEffect(() => {
    if (!run) return;
    const previous = lastSeen.current;
    lastSeen.current = { id: run.id, active: isActive };
    const sameRun = previous !== null && previous.id === run.id;
    const sawItEnd = sameRun && previous.active && !isActive;
    // Started here but already over at the first answer: still its end, seen for the first time.
    const endedBeforeFirstPoll = !sameRun && !isActive && run.id === startedHere;
    if (sawItEnd || endedBeforeFirstPoll) onFinishedRef.current?.(run);
  }, [run, isActive, startedHere]);

  return {
    run,
    isActive,
    isFinished: run !== null && !isActive,
    isLoading: id !== null && query.isLoading,
    pollError: query.error ?? null,
    isNotFound: query.error?.isNotFound ?? false,
    refetch: () => {
      void query.refetch();
    },
  };
}
