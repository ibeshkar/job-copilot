// What: short names for the Gmail API types (generated from the backend's schema).
// Why: the Gmail page reads many shapes; `Schemas["GmailEvidenceOut"]` everywhere is noise.

import type { Schemas } from "@/lib/api";

export type GmailStatus = Schemas["GmailStatusOut"];
export type GmailConsentInfo = Schemas["GmailConsentInfoOut"];
export type GmailLabel = Schemas["GmailLabelOut"];
export type GmailPreview = Schemas["GmailPreviewOut"];
export type GmailPreviewRow = Schemas["GmailPreviewRowOut"];
export type GmailPreviewState = Schemas["GmailPreviewStateOut"];
export type GmailSyncResult = Schemas["GmailSyncResultOut"];
export type GmailSyncState = Schemas["GmailSyncStateOut"];
export type GmailSyncError = Schemas["GmailSyncErrorOut"];
export type GmailEvidence = Schemas["GmailEvidenceOut"];
export type GmailEvidenceList = Schemas["GmailEvidenceListOut"];
export type GmailMove = Schemas["GmailMoveOut"];
export type GmailReviewItem = Schemas["GmailReviewItemOut"];
export type GmailReviewList = Schemas["GmailReviewListOut"];
export type GmailReviewResolution = Schemas["GmailReviewResolutionOut"];
export type GmailCandidate = Schemas["GmailCandidateOut"];
export type GmailUndo = Schemas["GmailUndoOut"];
export type GmailDisconnect = Schemas["GmailDisconnectOut"];
export type GmailDeleteData = Schemas["GmailDeleteDataOut"];
export type GmailFixtureState = Schemas["GmailFixtureStateOut"];
export type GmailOAuthStart = Schemas["GmailOAuthStartOut"];
export type GmailUpdate = Schemas["GmailUpdateOut"];
export type GmailUpdates = Schemas["GmailUpdatesOut"];
export type GmailInterview = Schemas["GmailInterviewOut"];
export type GmailInterviewDecision = Schemas["GmailInterviewDecisionOut"];
export type Board = Schemas["Board"];
export type JobCard = Schemas["JobCard"];

/** The chosen period: ISO days ("2026-09-03"). An empty start means "the server's default". */
export interface SyncWindow {
  after: string;
  /** Exclusive end; empty = until now, and new mail. */
  before: string;
}
