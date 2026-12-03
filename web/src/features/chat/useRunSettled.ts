// What: notices that a run has finished while the page still shows data from before its end,
//       reads the page data again (once per run) and then reports "settled".
// Why: the page data (a chat thread, an interview) carries the subject's `latest_run`. When
//      the followed run is finished but the page data names another run, or still says it is
//      running, the data is older than the run's outcome. Comparing the two works in every
//      case: a run that finished normally, one that was resumed after a reload, and one that
//      finished before the first poll (where no "running -> finished" change is ever seen).
// Used by: chat/Conversation.tsx, interview/InterviewView.tsx.

"use client";

import { useEffect, useRef, useState } from "react";

import type { Run, RunOut } from "@/lib/api";

export interface UseRunSettledOptions<TResult> {
  /** The run being followed (`useTrackedRun().run`). */
  run: Run<TResult> | null;
  /** True while the run is working or its first state is still loading. */
  active: boolean;
  /** `latest_run` of the page data on screen; `undefined` while that data is not loaded. */
  known: RunOut | null | undefined;
  /** Reads the page data again. Resolves when the new data is on screen (or failed to load). */
  refresh: () => Promise<unknown>;
  /** Called once per run, after `refresh` finished. */
  onSettled?: (run: Run<TResult>) => void;
}

/** Returns true while a finished run's outcome is being loaded. */
export function useRunSettled<TResult = unknown>({
  run,
  active,
  known,
  refresh,
  onSettled,
}: UseRunSettledOptions<TResult>): boolean {
  const [settledRunId, setSettledRunId] = useState<string | null>(null);
  const startedFor = useRef<string | null>(null);
  const latest = useRef({ refresh, onSettled });
  useEffect(() => {
    latest.current = { refresh, onSettled };
  }, [refresh, onSettled]);

  const upToDate =
    known !== null && known !== undefined && run !== null && known.id === run.id
      ? known.status === run.status
      : false;
  const settling =
    run !== null && !active && known !== undefined && !upToDate && settledRunId !== run.id;

  const finished = settling ? run : null;
  useEffect(() => {
    if (finished === null || startedFor.current === finished.id) return;
    startedFor.current = finished.id;
    void latest.current
      .refresh()
      .catch(() => undefined)
      .finally(() => {
        setSettledRunId(finished.id);
        latest.current.onSettled?.(finished);
      });
  }, [finished]);

  return settling;
}
