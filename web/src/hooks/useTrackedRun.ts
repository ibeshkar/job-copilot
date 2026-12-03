// What: remembers which run belongs to a subject ("job:3", "gmail:sync", …) and follows it.
// Why: reopening or refreshing a page must show the run that is already working — or the
//      failure it ended with — instead of starting (and paying for) the same work again.
//      The run id comes from, in this order:
//        1. the run just started in this component (`track`),
//        2. an active run the server reports for the subject (`initialRun`),
//        3. the id saved in sessionStorage for the subject (this browser tab),
//        4. the server's latest finished run (`initialRun`), e.g. to show its error.
// Used by: every page with a long action. See web/README.md, "Start and follow a run".

"use client";

import { useCallback, useEffect, useState } from "react";

import { isRunActive, isRunStatus } from "@/lib/api";
import type { Run, RunOut } from "@/lib/api";
import { removeStored, useStoredValue, writeStored } from "@/lib/browser-storage";

import { useRun, type UseRunOptions, type UseRunResult } from "./useRun";

export const RUN_STORAGE_PREFIX = "jc:run:";

/** The sessionStorage key that holds the active run id for a subject. */
export function runStorageKey(subject: string): string {
  return `${RUN_STORAGE_PREFIX}${subject}`;
}

export interface UseTrackedRunOptions<TResult = unknown> extends UseRunOptions<TResult> {
  /** The subject's latest run as the server reports it with the page data, if any. */
  initialRun?: RunOut | Run<TResult> | null;
}

export interface UseTrackedRunResult<TResult = unknown> extends UseRunResult<TResult> {
  /** The id being followed, or null when the subject has no run. */
  runId: string | null;
  /** Follow this run from now on (call it with the answer of the start request). */
  track: (run: Pick<RunOut, "id">) => void;
  /** Forget the run: hides progress and removes the saved id. */
  clear: () => void;
}

export function useTrackedRun<TResult = unknown>(
  subject: string | null,
  options: UseTrackedRunOptions<TResult> = {},
): UseTrackedRunResult<TResult> {
  const { initialRun = null } = options;
  const storageKey = subject === null ? null : runStorageKey(subject);
  const storedId = useStoredValue("session", storageKey);

  // The run started (or dismissed) in this component, per subject.
  const [local, setLocal] = useState<{ subject: string; id: string | null } | null>(null);
  const localForSubject = local !== null && local.subject === subject ? local : null;

  const serverIsActive =
    initialRun !== null &&
    isRunStatus(initialRun.status) &&
    isRunActive({ status: initialRun.status });

  let runId: string | null;
  if (subject === null) runId = null;
  else if (localForSubject !== null) runId = localForSubject.id;
  else if (serverIsActive && initialRun) runId = initialRun.id;
  else runId = storedId ?? initialRun?.id ?? null;

  const followed = useRun<TResult>(runId, {
    ...options,
    startedHere: localForSubject?.id ?? null,
  });

  // A run the server no longer knows (data deleted, other account) is not worth remembering.
  const { isNotFound } = followed;
  useEffect(() => {
    if (isNotFound && storageKey !== null && storedId !== null && storedId === runId) {
      removeStored("session", storageKey);
    }
  }, [isNotFound, storageKey, storedId, runId]);

  const track = useCallback(
    (run: Pick<RunOut, "id">) => {
      if (subject === null) return;
      writeStored("session", runStorageKey(subject), run.id);
      setLocal({ subject, id: run.id });
    },
    [subject],
  );

  const clear = useCallback(() => {
    if (subject === null) return;
    removeStored("session", runStorageKey(subject));
    setLocal({ subject, id: null });
  }, [subject]);

  return { ...followed, runId, track, clear };
}
