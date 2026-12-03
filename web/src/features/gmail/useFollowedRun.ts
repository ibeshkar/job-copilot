// What: follows a mailbox run (preview, import, sync) like `useTrackedRun`, and calls
//       `onSettled` exactly once when a run ends — also when it ended before the first poll.
// Why: `useTrackedRun` reports an end only when it saw the run active first. A sync of a few
//      new emails finishes within milliseconds: the first poll already answers "succeeded",
//      so the page would never learn that it has to read the queue and the timeline again.
//      A run started here is therefore remembered and settled as soon as it is seen finished.
// Used by: GmailView.tsx, ImportSetup.tsx.

"use client";

import { useCallback, useEffect, useRef } from "react";

import { useTrackedRun, type UseTrackedRunOptions, type UseTrackedRunResult } from "@/hooks";
import { isRunActive, type Run, type RunOut } from "@/lib/api";

export interface UseFollowedRunOptions<TResult> {
  /** The subject's latest run as the server reports it with the page data. */
  initialRun?: UseTrackedRunOptions<TResult>["initialRun"];
  /** Called once per run when it succeeded, failed or was interrupted. */
  onSettled: (run: Run<TResult>) => void;
}

export function useFollowedRun<TResult = unknown>(
  subject: string | null,
  options: UseFollowedRunOptions<TResult>,
): UseTrackedRunResult<TResult> {
  const { initialRun, onSettled } = options;
  const onSettledRef = useRef(onSettled);
  useEffect(() => {
    onSettledRef.current = onSettled;
  }, [onSettled]);

  /** The run started in this component whose end was not reported yet. */
  const awaited = useRef<string | null>(null);
  /** The last run whose end was reported (never report one twice). */
  const settled = useRef<string | null>(null);

  const settle = useCallback((run: Run<TResult>) => {
    if (settled.current === run.id) return;
    settled.current = run.id;
    if (awaited.current === run.id) awaited.current = null;
    onSettledRef.current(run);
  }, []);

  const tracked = useTrackedRun<TResult>(subject, { initialRun, onFinished: settle });
  const { run, track: trackRun } = tracked;

  useEffect(() => {
    if (run && awaited.current === run.id && !isRunActive(run)) settle(run);
  }, [run, settle]);

  const track = useCallback(
    (started: Pick<RunOut, "id">) => {
      awaited.current = started.id;
      trackRun(started);
    },
    [trackRun],
  );

  return { ...tracked, track };
}
