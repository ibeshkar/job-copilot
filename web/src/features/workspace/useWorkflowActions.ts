// What: the five actions that move a job's workflow on (start, retry, fit review, claim review,
//       draft review), each as a run with its own Idempotency-Key, plus `useRunSettled`.
// Why: every one of them may cost money, so each click is sent with one key (a repeated
//      request returns the run that already started) and nothing here ever starts by itself.
//      When the API refuses a request because the page is out of date — another step is still
//      running ("busy"), the review was already answered, the revision is no longer the newest
//      — the snapshot is read again and a run that is still working is shown instead of an
//      error.
// Used by: WorkspaceView.

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";

import { useStartRun, type UseStartRunResult } from "@/hooks";
import { api, isRunActive, isRunStatus, unwrap, type ApiError, type Run } from "@/lib/api";
import type { RunOut } from "@/lib/api";

import { fetchWorkflow, invalidateJob, workspaceKeys } from "./api";
import { isStaleStateCode } from "./errors";
import type { ClaimDecision, DraftReviewRequest, FitReviewRequest, StepResult } from "./types";

export interface WorkflowActions {
  start: UseStartRunResult<{ restart: boolean }>;
  retry: UseStartRunResult<void>;
  fitReview: UseStartRunResult<FitReviewRequest>;
  claimReview: UseStartRunResult<ClaimDecision[]>;
  draftReview: UseStartRunResult<DraftReviewRequest>;
}

export function useWorkflowActions(
  jobId: number,
  track: (run: Pick<RunOut, "id">) => void,
): WorkflowActions {
  const queryClient = useQueryClient();
  const path = { job_id: jobId };

  // A run that is already finished when the start request answers (a repeated key, a very
  // short step) never goes through "active → finished" on this page: refresh right away.
  const onStarted = useCallback(
    (run: Run<StepResult>) => {
      track(run);
      if (!isRunActive(run)) void invalidateJob(queryClient, jobId);
    },
    [track, queryClient, jobId],
  );

  // The page was out of date: read the saved state again, and follow the run that is working.
  const onError = useCallback(
    (error: ApiError) => {
      if (!isStaleStateCode(error.code)) return;
      void (async () => {
        try {
          const fresh = await queryClient.fetchQuery({
            queryKey: workspaceKeys.workflow(jobId),
            queryFn: () => fetchWorkflow(jobId),
            staleTime: 0,
          });
          const latest = fresh.latest_run;
          if (latest && isRunStatus(latest.status) && isRunActive({ status: latest.status })) {
            track(latest);
          }
        } catch {
          // The snapshot's own query shows the problem.
        }
        void invalidateJob(queryClient, jobId);
      })();
    },
    [queryClient, jobId, track],
  );

  const start = useStartRun<{ restart: boolean }, StepResult>({
    start: async ({ restart }, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/workflow/start", {
          params: { path, header: context.headers },
          body: { restart },
        }),
      ),
    onStarted,
    onError,
  });

  const retry = useStartRun<void, StepResult>({
    start: async (_variables, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/workflow/retry", {
          params: { path, header: context.headers },
        }),
      ),
    onStarted,
    onError,
  });

  const fitReview = useStartRun<FitReviewRequest, StepResult>({
    start: async (body, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/workflow/fit-review", {
          params: { path, header: context.headers },
          body,
        }),
      ),
    onStarted,
    onError,
  });

  const claimReview = useStartRun<ClaimDecision[], StepResult>({
    start: async (decisions, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/workflow/claim-review", {
          params: { path, header: context.headers },
          body: { decisions },
        }),
      ),
    onStarted,
    onError,
  });

  const draftReview = useStartRun<DraftReviewRequest, StepResult>({
    start: async (body, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/workflow/draft-review", {
          params: { path, header: context.headers },
          body,
        }),
      ),
    onStarted,
    onError,
  });

  return { start, retry, fitReview, claimReview, draftReview };
}

/**
 * Calls `onSettled` once for every run that is seen finished (succeeded, failed or
 * interrupted) unless the page's data already shows that outcome.
 *
 * `useTrackedRun`'s `onFinished` only fires when the run was seen active first. A run that
 * finishes before its first poll would leave the page on the old state; this closes that gap
 * without asking twice for a run the page data already reflects (e.g. after a reload).
 */
export function useRunSettled(
  run: Pick<Run, "id" | "status"> | null,
  alreadyReflected: boolean,
  onSettled: () => void,
): void {
  const handled = useRef<string | null>(null);
  const callback = useRef(onSettled);
  useEffect(() => {
    callback.current = onSettled;
  }, [onSettled]);
  const settledId = run !== null && !isRunActive(run) ? run.id : null;
  useEffect(() => {
    if (settledId === null || handled.current === settledId) return;
    handled.current = settledId;
    if (!alreadyReflected) callback.current();
  }, [settledId, alreadyReflected]);
}
