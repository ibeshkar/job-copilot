// What: the one vocabulary for status labels — board stages, workflow states, data origin.
// Why: the same state must look and read the same on the board, in a job, in Gmail review and
//      in discovery. Pages use <StatusBadge>; they never pick a badge colour themselves.

import type { RunStatus } from "@/lib/api/types";

import type { StageTokenName, ToneName } from "./tokens";

export interface StatusStyle {
  label: string;
  tone: ToneName;
  /** One sentence for tooltips and screen readers. */
  description: string;
}

export const BOARD_STAGES = ["saved", "applied", "interview", "offer", "rejected"] as const;
export type BoardStage = (typeof BOARD_STAGES)[number];

export const boardStageStyles: Record<BoardStage, StatusStyle> = {
  saved: { label: "Saved", tone: "neutral", description: "Saved, not applied yet." },
  applied: { label: "Applied", tone: "blue", description: "You confirmed the application." },
  interview: {
    label: "Interview",
    tone: "violet",
    description: "An interview is planned or done.",
  },
  offer: { label: "Offer", tone: "green", description: "You received an offer." },
  rejected: { label: "Rejected", tone: "red", description: "The employer declined." },
};

export const WORKFLOW_STATES = [
  "needs_review",
  "running",
  "failed",
  "interrupted",
  "done",
] as const;
export type WorkflowState = (typeof WORKFLOW_STATES)[number];

export const workflowStateStyles: Record<WorkflowState, StatusStyle> = {
  needs_review: {
    label: "Needs your review",
    tone: "amber",
    description: "Waiting for your decision before it continues.",
  },
  running: { label: "Running", tone: "blue", description: "Working on it now." },
  failed: { label: "Failed", tone: "red", description: "A step failed. Finished steps are kept." },
  interrupted: {
    label: "Interrupted",
    tone: "orange",
    description: "Stopped before it finished. Finished steps are kept; retry to continue.",
  },
  done: { label: "Done", tone: "green", description: "Finished." },
};

export const DATA_ORIGINS = ["fixture", "live", "upload"] as const;
export type DataOrigin = (typeof DATA_ORIGINS)[number];

export const dataOriginStyles: Record<DataOrigin, StatusStyle> = {
  fixture: {
    label: "Fixture data",
    tone: "amber",
    description: "Built-in sample data, not fetched from the real service.",
  },
  live: { label: "Live", tone: "green", description: "Fetched from the real service." },
  upload: { label: "Your upload", tone: "neutral", description: "A file you added yourself." },
};

/** The workflow state that a background run's status maps to. */
export function workflowStateForRun(status: RunStatus): WorkflowState {
  switch (status) {
    case "queued":
    case "running":
      return "running";
    case "succeeded":
      return "done";
    case "failed":
      return "failed";
    case "interrupted":
      return "interrupted";
  }
}

/** Job workflow stages reported by the API (`WorkflowView.stage`). */
export type JobWorkflowStage =
  | "not_started"
  | "interrupted"
  | "fit_review"
  | "claim_check"
  | "draft_review"
  | "finished"
  | "failed";

/** The workflow state to show for a job's stage; `null` when there is nothing to show yet. */
export function workflowStateForStage(stage: JobWorkflowStage): WorkflowState | null {
  switch (stage) {
    case "fit_review":
    case "claim_check":
    case "draft_review":
      return "needs_review";
    case "finished":
      return "done";
    case "failed":
      return "failed";
    case "interrupted":
      return "interrupted";
    case "not_started":
      return null;
  }
}

/**
 * The stage colours (dot and chip, see tokens.ts → `stages`) of each board stage. Rejected is
 * shown as the neutral "closed" stage.
 */
export const boardStageTokens: Record<BoardStage, StageTokenName> = {
  saved: "saved",
  applied: "applied",
  interview: "interview",
  offer: "offer",
  rejected: "closed",
};

export function isBoardStage(value: string): value is BoardStage {
  return (BOARD_STAGES as readonly string[]).includes(value);
}
