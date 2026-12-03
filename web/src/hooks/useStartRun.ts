// What: starts a background run with an idempotency key.
// Why: one user click = one key. If the request is repeated automatically (the network
//      dropped, the server answered 502/503/504), the same key is sent again and the server
//      answers with the run it already started — no second paid model call. A second click
//      while the request is in flight is ignored. A new click (e.g. Retry after a failure) is
//      a new intent and gets a new key.
// Used by: every page with a long action. See web/README.md, "Start and follow a run".

"use client";

import { useMutation } from "@tanstack/react-query";
import { useCallback, useRef } from "react";

import { ApiError, IDEMPOTENCY_HEADER, toApiError, toRun } from "@/lib/api";
import type { Run, RunOut } from "@/lib/api";
import { randomId } from "@/lib/ids";

export const START_RUN_MAX_RETRIES = 2;

export interface StartRunContext {
  /** The key for this click. */
  idempotencyKey: string;
  /** Ready-made header object: `{ "Idempotency-Key": key }`. */
  headers: Record<typeof IDEMPOTENCY_HEADER, string>;
}

export interface UseStartRunOptions<TVariables, TResult = unknown> {
  /** Calls the API endpoint that starts the run. Must pass `context.headers` along. */
  start: (variables: TVariables, context: StartRunContext) => Promise<RunOut>;
  /** Called with the run the server answered with — usually `tracked.track`. */
  onStarted?: (run: Run<TResult>) => void;
  onError?: (error: ApiError) => void;
}

export interface UseStartRunResult<TVariables> {
  /** Start the run for this click. Ignored while a start request is in flight. */
  start: (variables: TVariables) => void;
  isStarting: boolean;
  /** Why the start request failed (not why the run failed — that is on the run itself). */
  error: ApiError | null;
  reset: () => void;
}

interface Attempt<TVariables> {
  variables: TVariables;
  idempotencyKey: string;
}

/** Automatic retries are for "no answer arrived"; a real answer (4xx, 500) is final. */
export function shouldRetryStart(failureCount: number, error: unknown): boolean {
  if (failureCount >= START_RUN_MAX_RETRIES) return false;
  if (!(error instanceof ApiError)) return false;
  return error.status === 0 || error.status === 502 || error.status === 503 || error.status === 504;
}

export function useStartRun<TVariables = void, TResult = unknown>(
  options: UseStartRunOptions<TVariables, TResult>,
): UseStartRunResult<TVariables> {
  const { start, onStarted, onError } = options;
  const inFlight = useRef(false);

  const mutation = useMutation<Run<TResult>, ApiError, Attempt<TVariables>>({
    mutationFn: async ({ variables, idempotencyKey }) => {
      try {
        const raw = await start(variables, {
          idempotencyKey,
          headers: { [IDEMPOTENCY_HEADER]: idempotencyKey },
        });
        return toRun<TResult>(raw);
      } catch (error) {
        throw toApiError(error);
      }
    },
    // The retry re-runs mutationFn with the same variables, so the key is reused.
    retry: shouldRetryStart,
    retryDelay: (attempt) => Math.min(500 * 2 ** attempt, 4000),
    onSuccess: (run) => onStarted?.(run),
    onError: (error) => onError?.(error),
    onSettled: () => {
      inFlight.current = false;
    },
  });

  const { mutate, isPending } = mutation;
  const startOnce = useCallback(
    (variables: TVariables) => {
      // A ref, not `isPending`: two clicks in one tick both see the old render's state.
      if (inFlight.current) return;
      inFlight.current = true;
      mutate({ variables, idempotencyKey: randomId() });
    },
    [mutate],
  );

  return {
    start: startOnce,
    isStarting: isPending,
    error: mutation.error ?? null,
    reset: mutation.reset,
  };
}
