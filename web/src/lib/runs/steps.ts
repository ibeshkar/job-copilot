// What: turns a run's raw progress messages into the step list that <RunProgress> shows.
// Why: the backend reports progress as plain messages (app/services/runs.py):
//        "Reading the job posting…"                      a step that is running now
//        "Read the job posting: Senior Android Engineer"  a step that finished
//      A finished message whose topic (the text before ": ") was reported before replaces that
//      line, so a retry updates "Searched your documents: 7 …" instead of adding a second line.
//      When a run fails, the finished steps stay and the failure is attached to the step that
//      was running — recovery sits beside the step that needs it.

import type { Run } from "@/lib/api/types";

export type StepState = "done" | "running" | "waiting" | "failed" | "interrupted";

export interface RunStep {
  /** Stable key for React and for matching a step across polls. */
  key: string;
  label: string;
  state: StepState;
  /** Set on the failed/interrupted step: the message to show beside it. */
  error?: string;
}

const ELLIPSIS = /(…|\.\.\.)$/;

export const DEFAULT_FAILURE_MESSAGE = "This step didn't finish. Please try again.";
export const DEFAULT_INTERRUPTED_MESSAGE =
  "This stopped before it finished. Finished steps are saved; retry to continue.";

/** True when the message describes work in progress (it ends with an ellipsis). */
export function isRunningMessage(message: string): boolean {
  return ELLIPSIS.test(message.trim());
}

/** What a progress message is about: the text before ": ", without a trailing ellipsis. */
export function stepTopic(message: string): string {
  const head = message.split(": ", 1)[0] ?? message;
  return head.trim().replace(ELLIPSIS, "").trim();
}

function withoutEllipsis(message: string): string {
  return message.trim().replace(ELLIPSIS, "").trim();
}

type RunLike = Pick<Run, "status" | "progress" | "error_message">;

/** The steps to show for a run, oldest first. Finished steps are always kept. */
export function deriveSteps(run: RunLike): RunStep[] {
  const finished = new Map<string, string>();
  let current: string | null = null;

  for (const raw of run.progress ?? []) {
    const message = raw.trim();
    if (!message) continue;
    if (isRunningMessage(message)) {
      current = withoutEllipsis(message);
    } else {
      finished.set(stepTopic(message), message);
      current = null;
    }
  }

  const steps: RunStep[] = [...finished].map(([topic, label]) => ({
    key: `done:${topic}`,
    label,
    state: "done",
  }));

  switch (run.status) {
    case "queued":
      steps.push({ key: "current", label: current ?? "Waiting to start", state: "waiting" });
      break;
    case "running":
      steps.push({ key: "current", label: current ?? "Working", state: "running" });
      break;
    case "succeeded":
      if (current) steps.push({ key: "current", label: current, state: "done" });
      break;
    case "failed":
      steps.push({
        key: "current",
        label: current ?? (steps.length ? "Next step" : "Getting started"),
        state: "failed",
        error: run.error_message || DEFAULT_FAILURE_MESSAGE,
      });
      break;
    case "interrupted":
      steps.push({
        key: "current",
        label: current ?? (steps.length ? "Next step" : "Getting started"),
        state: "interrupted",
        error: run.error_message || DEFAULT_INTERRUPTED_MESSAGE,
      });
      break;
  }
  return steps;
}
