// What: short names for the API types the job workspace uses.
// Why: the page is drawn from one snapshot (`GET /jobs/{id}/workflow`); every component names
//      its parts the same way. All types come from the generated schema — none are hand-made.

import type { Schemas } from "@/lib/api";

export type Snapshot = Schemas["WorkflowSnapshotOut"];
export type Stage = Snapshot["stage"];
export type FitView = Schemas["FitView"];
export type RequirementFit = Schemas["RequirementFit"];
export type MatchStatus = RequirementFit["status"];
export type Evidence = Schemas["Evidence"];
export type ClaimView = Schemas["ClaimView"];
export type ClaimDecision = Schemas["ClaimDecisionIn"];
export type DraftRevision = Schemas["DraftRevision"];
export type DraftRevisionSummary = Schemas["DraftRevisionSummary"];
export type DraftsIn = Schemas["DraftsIn"];
export type CoverLetter = Schemas["CoverLetter"];
export type FactCheck = Schemas["FactCheck"];
export type ApprovalInfo = Schemas["ApprovalInfo"];
export type FailureInfo = Schemas["FailureInfo"];
export type AllowedActions = Schemas["AllowedActions"];
export type JobDetail = Schemas["JobDetail"];
export type PostingView = Schemas["PostingView"];
export type CompanyState = Schemas["CompanyState"];
export type SalaryState = Schemas["SalaryState"];
export type BoardEvent = Schemas["BoardEventOut"];
export type Rating = Schemas["RatingOut"];
export type FitReviewRequest = Schemas["FitReviewRequest"];
export type DraftReviewRequest = Schemas["DraftReviewRequest"];

/** What a workflow step's run reports as its `result` (untyped in the OpenAPI schema). */
export interface StepResult {
  ok?: boolean;
  job_id?: number;
  stage?: string;
  message?: string;
  code?: string;
  retryable?: boolean;
  failed_step?: string;
  preserved?: string[];
  retry_action?: string;
}

/** Every `can.*` switch off: what the page assumes when the snapshot carries none. */
export const NO_ACTIONS: AllowedActions = {
  approve: false,
  claim_review: false,
  draft_review: false,
  edit_drafts: false,
  export_final: false,
  fit_review: false,
  mark_applied: false,
  restart: false,
  retry: false,
  start: false,
};
