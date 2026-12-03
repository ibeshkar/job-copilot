// What: the decisions the job workspace makes from the snapshot, as pure functions: where the
//       user is in the journey, how requirements are grouped with their evidence and gaps,
//       what the approval state allows, how a failure is shown, and how the draft editor's
//       text maps to the API's fields.
// Why: every rule here is something a job seeker relies on ("is this the approved letter?",
//      "is this skill a gap?"). Pure functions keep them testable without rendering.
// Used by: every component in this folder.

import type { Run } from "@/lib/api";

import type {
  AllowedActions,
  ApprovalInfo,
  ClaimDecision,
  ClaimView,
  CoverLetter,
  DraftRevision,
  DraftRevisionSummary,
  DraftsIn,
  FailureInfo,
  FitView,
  MatchStatus,
  RequirementFit,
  Snapshot,
  Stage,
} from "./types";

// ---------------------------------------------------------------- the journey

export const STEP_KEYS = ["posting", "fit", "claims", "draft", "approved"] as const;
export type StepKey = (typeof STEP_KEYS)[number];

export const STEP_LABELS: Record<StepKey, string> = {
  posting: "Posting",
  fit: "Fit review",
  claims: "Your claims",
  draft: "Draft",
  approved: "Approved",
};

export type StepState = "done" | "current" | "upcoming";

export interface JourneyStep {
  key: StepKey;
  label: string;
  state: StepState;
  /** True when this step has something to look at (its section can be opened). */
  available: boolean;
}

/** True when the user ended the journey at the fit review ("not a fit"). */
export function stoppedAtFit(snapshot: Pick<Snapshot, "stage" | "review_action">): boolean {
  return snapshot.stage === "finished" && snapshot.review_action === "stop";
}

/** The step the journey stands at, read from what is saved (never from a guess). */
export function currentStep(snapshot: Snapshot): StepKey {
  if (snapshot.current_draft) {
    return snapshot.approval?.status === "approved" ? "approved" : "draft";
  }
  if (snapshot.stage === "claim_check" || (snapshot.claims?.length ?? 0) > 0) return "claims";
  if (snapshot.stage === "fit_review" || snapshot.fit) return "fit";
  return "posting";
}

/** The section a step opens. "Approved" is a state of the draft, not another screen. */
export function sectionOf(step: StepKey): Exclude<StepKey, "approved"> {
  return step === "approved" ? "draft" : step;
}

export function journeySteps(snapshot: Snapshot): JourneyStep[] {
  const current = currentStep(snapshot);
  const currentIndex = STEP_KEYS.indexOf(current);
  const available: Record<StepKey, boolean> = {
    posting: true,
    fit: Boolean(snapshot.fit),
    claims: (snapshot.claims?.length ?? 0) > 0,
    draft: Boolean(snapshot.current_draft),
    approved: Boolean(snapshot.current_draft),
  };
  return STEP_KEYS.map((key, index) => {
    let state: StepState = index < currentIndex ? "done" : "upcoming";
    if (index === currentIndex) state = "current";
    // An approved letter is the end of the journey: nothing is left to do on that step.
    if (key === "approved" && current === "approved") state = "done";
    return { key, label: STEP_LABELS[key], state, available: available[key] };
  });
}

/** One sentence: where the user is and what happens next. */
export function nextHint(snapshot: Snapshot, running: boolean): string {
  if (running) {
    return "Working on it. This page updates by itself — you can leave and come back.";
  }
  switch (snapshot.stage) {
    case "not_started":
      return "Next: check how your documents match this posting.";
    case "interrupted":
      return "The last step didn't finish. Resume to continue from the last saved step.";
    case "failed":
      return "The analysis couldn't run on this posting. See what happened below.";
    case "fit_review":
      return "Next: read each requirement with its evidence, then decide whether to continue.";
    case "claim_check":
      return "Next: approve, edit or reject each claim. The drafts are written only from the claims you keep.";
    case "draft_review":
      return "Next: edit the drafts if you like, then approve the revision you want to send.";
    case "finished":
      break;
  }
  if (stoppedAtFit(snapshot)) return "You stopped here: you decided this job isn't a fit.";
  switch (snapshot.approval?.status) {
    case "approved":
      return "Approved. Download the final letter or mark the job as applied.";
    case "needs_review":
      return "You edited after approving. Review and approve the newest revision before you send it.";
    default:
      return snapshot.current_draft
        ? "Next: approve this revision to get the final letter."
        : "This application is finished.";
  }
}

export const STAGE_ANNOUNCEMENTS: Record<Stage, string> = {
  not_started: "Nothing has run for this job yet.",
  interrupted: "The last step didn't finish. You can resume it.",
  failed: "The analysis couldn't run on this posting.",
  fit_review: "The fit review is ready.",
  claim_check: "Your claims are ready to review.",
  draft_review: "Your drafts are ready.",
  finished: "This step is finished.",
};

/** The heading above the progress of a run, by its kind. */
export function runTitle(kind: string | null | undefined): string {
  switch (kind) {
    case "analyse_fit":
      return "Checking your fit";
    case "retry":
      return "Resuming from the last saved step";
    case "fit_review":
      return "Applying your fit decision";
    case "claim_review":
      return "Writing your drafts";
    case "draft_review":
      return "Updating your drafts";
    default:
      return "Working";
  }
}

// ---------------------------------------------------------------- fit: requirement ↔ evidence ↔ gap

export type RequirementFilter = "all" | "gaps";

export interface MatchStyle {
  label: string;
  tone: "green" | "amber" | "red" | "neutral";
  /** The group heading in the fit review. */
  group: string;
}

export const MATCH_STYLES: Record<MatchStatus, MatchStyle> = {
  missing: { label: "Gap", tone: "red", group: "Not found in your documents" },
  partial: { label: "Partly met", tone: "amber", group: "Partly covered" },
  not_assessed: { label: "Not assessed", tone: "neutral", group: "Not assessed" },
  met: { label: "Met", tone: "green", group: "Met" },
};

/** Gaps first: what needs the user's attention is at the top. */
export const MATCH_ORDER: readonly MatchStatus[] = ["missing", "partial", "not_assessed", "met"];

export interface RequirementGroup {
  status: MatchStatus;
  heading: string;
  items: RequirementFit[];
}

export function isGap(requirement: Pick<RequirementFit, "status">): boolean {
  return requirement.status === "missing" || requirement.status === "partial";
}

/**
 * The requirements grouped by status (gaps first), must-haves before nice-to-haves inside a
 * group. Each item keeps its evidence and its gap note, so a row shows all three together.
 * "gaps" keeps what the API lists in `fit.gaps` (partly met or missing).
 */
export function groupRequirements(
  fit: Pick<FitView, "requirements" | "gaps">,
  filter: RequirementFilter = "all",
): RequirementGroup[] {
  const gapIds = new Set(fit.gaps);
  const shown =
    filter === "gaps"
      ? fit.requirements.filter((r) => gapIds.has(r.id) || isGap(r))
      : fit.requirements;
  return MATCH_ORDER.map((status) => ({
    status,
    heading: MATCH_STYLES[status].group,
    items: shown
      .filter((r) => r.status === status)
      .sort((a, b) => Number(b.importance === "must") - Number(a.importance === "must")),
  })).filter((group) => group.items.length > 0);
}

export const BAND_LABELS: Record<FitView["band"], string> = {
  strong: "Strong match",
  partial: "Partial match",
  weak: "Weak match",
};

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** "5 met · 2 partly met · 1 not found" — the counts next to the score. */
export function countsSummary(fit: Pick<FitView, "counts">): string {
  const { met, partial, missing } = fit.counts;
  return [`${met} met`, `${partial} partly met`, `${missing} not found in your documents`].join(
    " · ",
  );
}

export function mustGapsSummary(fit: Pick<FitView, "counts">): string | null {
  const count = fit.counts.must_gaps;
  if (count === 0) return null;
  return `${plural(count, "must-have is", "must-haves are")} not fully met.`;
}

/**
 * True when the evidence behind the assessment may be incomplete. The snapshot has no
 * dedicated flag yet; if the API adds one (`retrieval_degraded` / `evidence_incomplete` on the
 * fit view) it is picked up here. Until then the only signal is "nothing was found at all".
 */
export function evidenceIncomplete(fit: FitView): boolean {
  const extra = fit as unknown as Record<string, unknown>;
  if (extra.retrieval_degraded === true || extra.evidence_incomplete === true) return true;
  return (
    fit.requirements.length > 0 && fit.requirements.every((r) => (r.evidence ?? []).length === 0)
  );
}

// ---------------------------------------------------------------- claims

export type ClaimAction = "approve" | "edit" | "reject";

export interface ClaimChoice {
  action: ClaimAction;
  /** The wording in the editor (only sent for "edit"). */
  text: string;
}

export type ClaimChoices = Record<string, ClaimChoice>;

/**
 * The starting choices: a claim backed by the user's documents is kept, one without evidence
 * is left out until the user says it is true (nothing unconfirmed slips into a letter).
 */
export function initialClaimChoices(claims: readonly ClaimView[]): ClaimChoices {
  const choices: ClaimChoices = {};
  for (const claim of claims) {
    choices[claim.id] = { action: claim.supported ? "approve" : "reject", text: claim.text };
  }
  return choices;
}

/** The request body: one decision per claim, in the order shown. */
export function claimDecisions(
  claims: readonly ClaimView[],
  choices: ClaimChoices,
): ClaimDecision[] {
  return claims.map((claim) => {
    const choice = choices[claim.id] ?? { action: "reject", text: claim.text };
    if (choice.action === "edit") {
      return { id: claim.id, action: "edit", text: choice.text.trim() };
    }
    return { id: claim.id, action: choice.action };
  });
}

export function keptCount(claims: readonly ClaimView[], choices: ClaimChoices): number {
  return claims.filter((claim) => (choices[claim.id]?.action ?? "reject") !== "reject").length;
}

export const CLAIM_DECISION_LABELS: Record<ClaimView["user_decision"], string> = {
  pending: "Not decided",
  approved: "Approved",
  edited: "Edited by you",
  removed: "Rejected",
};

// ---------------------------------------------------------------- drafts: editor text ↔ API fields

/** What the draft editor holds: plain text, one field per part of the letter. */
export interface EditorValue {
  /** One bullet per line. */
  bullets: string;
  subject: string;
  salutation: string;
  /** Paragraphs separated by an empty line. */
  body: string;
  closing: string;
  recipient_company: string;
  recipient_department: string;
  recipient_city_country: string;
}

export const EDITOR_FIELDS: readonly (keyof EditorValue)[] = [
  "bullets",
  "subject",
  "salutation",
  "body",
  "closing",
  "recipient_company",
  "recipient_department",
  "recipient_city_country",
];

export function editorValueOf(
  revision: Pick<DraftRevision, "cv_bullets" | "cover_letter">,
): EditorValue {
  const letter = revision.cover_letter;
  return {
    bullets: revision.cv_bullets.join("\n"),
    subject: letter.subject,
    salutation: letter.salutation,
    body: letter.body_paragraphs.join("\n\n"),
    closing: letter.closing,
    recipient_company: letter.recipient_company,
    recipient_department: letter.recipient_department ?? "",
    recipient_city_country: letter.recipient_city_country ?? "",
  };
}

/** A stored draft is only used when it still has the editor's shape. */
export function isEditorValue(value: unknown): value is EditorValue {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return EDITOR_FIELDS.every((field) => typeof record[field] === "string");
}

export function splitParagraphs(text: string): string[] {
  return text
    .split(/\n[ \t]*\n/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean);
}

export function splitBullets(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/**
 * The API body for the editor's text. The sender's and the contact person's names are left
 * out on purpose: the server keeps the ones of the revision being edited.
 */
export function toDraftsIn(value: EditorValue): DraftsIn {
  return {
    cv_bullets: splitBullets(value.bullets),
    cover_letter: {
      body_paragraphs: splitParagraphs(value.body),
      subject: value.subject.trim(),
      salutation: value.salutation.trim(),
      closing: value.closing.trim(),
      recipient_company: value.recipient_company.trim(),
      recipient_department: value.recipient_department.trim() || null,
      recipient_city_country: value.recipient_city_country.trim() || null,
    },
  };
}

/** True when saving `value` would change something (whitespace-only differences don't). */
export function isDirty(value: EditorValue, base: EditorValue): boolean {
  return JSON.stringify(toDraftsIn(value)) !== JSON.stringify(toDraftsIn(base));
}

/** The letter as running text, for reading and for comparing two revisions. */
export function letterText(letter: CoverLetter): string {
  return [letter.subject, letter.salutation, ...letter.body_paragraphs, letter.closing]
    .map((part) => part.trim())
    .filter(Boolean)
    .join("\n\n");
}

export function bulletsText(bullets: readonly string[]): string {
  return bullets.map((bullet) => `• ${bullet}`).join("\n");
}

/** Which editor field a server field error belongs to (`error.fields` keys). */
export const DRAFT_FIELD_OF_ERROR: Record<string, keyof EditorValue> = {
  cv_bullets: "bullets",
  body_paragraphs: "body",
  subject: "subject",
  salutation: "salutation",
  closing: "closing",
  recipient_company: "recipient_company",
  recipient_department: "recipient_department",
  recipient_city_country: "recipient_city_country",
};

export function revisionLabel(revision: Pick<DraftRevisionSummary, "version">): string {
  return `Revision ${revision.version}`;
}

export function authorLabel(revision: Pick<DraftRevisionSummary, "is_user_edited">): string {
  return revision.is_user_edited ? "Edited by you" : "AI draft";
}

// ---------------------------------------------------------------- approval bound to a revision

export type ApprovalKind = "no_draft" | "not_approved" | "approved" | "needs_review";

export interface ApprovalView {
  kind: ApprovalKind;
  /** The badge text: says which revision is approved, at a glance. */
  badge: string;
  /** One sentence for the notice above the editor. */
  message: string;
  approvedVersion: number | null;
  approvedRevisionId: string | null;
  currentVersion: number | null;
  currentRevisionId: string | null;
  /** "Approve revision N" may be offered for the newest revision. */
  canApprove: boolean;
  /** How approving works at this stage: the workflow's review, or a direct approval. */
  approveVia: "draft_review" | "direct" | null;
  /** Final export and "applied with this letter": only for the approved, newest revision. */
  canUseApproval: boolean;
  canWithdraw: boolean;
}

/**
 * What the approval state allows. `dirty` = the editor holds unsaved changes: they are not
 * part of any revision, so nothing that relies on an approval is offered until they are saved
 * (as a new revision that needs review) or discarded.
 */
export function approvalView(
  snapshot: Pick<Snapshot, "approval" | "current_draft" | "can" | "stage">,
  dirty = false,
): ApprovalView {
  const approval: ApprovalInfo = snapshot.approval ?? { status: "none" };
  const current = snapshot.current_draft ?? null;
  const base = {
    approvedVersion: approval.approved_version ?? null,
    approvedRevisionId: approval.approved_revision_id ?? null,
    currentVersion: current?.version ?? null,
    currentRevisionId: current?.revision_id ?? null,
  };
  if (current === null) {
    return {
      ...base,
      kind: "no_draft",
      badge: "No draft yet",
      message: "There is no draft to approve yet.",
      canApprove: false,
      approveVia: null,
      canUseApproval: false,
      canWithdraw: false,
    };
  }
  const can = snapshot.can;
  const approveVia: ApprovalView["approveVia"] = can?.draft_review
    ? "draft_review"
    : can?.approve
      ? "direct"
      : null;
  const unsaved = dirty ? " You have unsaved edits that are not part of it." : "";
  if (approval.status === "approved") {
    return {
      ...base,
      kind: "approved",
      badge: `Approved · revision ${base.approvedVersion ?? current.version}`,
      message: `Revision ${base.approvedVersion ?? current.version} is approved.${unsaved}`,
      canApprove: false,
      approveVia: null,
      canUseApproval: !dirty && Boolean(can?.export_final || can?.mark_applied),
      canWithdraw: true,
    };
  }
  if (approval.status === "needs_review") {
    return {
      ...base,
      kind: "needs_review",
      badge: `Needs review · revision ${base.approvedVersion} is the approved one`,
      message: `You edited after approving — revision ${base.approvedVersion} is approved, revision ${current.version} needs review.${unsaved}`,
      canApprove: !dirty && approveVia !== null,
      approveVia,
      canUseApproval: false,
      canWithdraw: true,
    };
  }
  return {
    ...base,
    kind: "not_approved",
    badge: "Not approved yet",
    message: `No revision is approved yet. Approve revision ${current.version} when it says what you want to send.${unsaved}`,
    canApprove: !dirty && approveVia !== null,
    approveVia,
    canUseApproval: false,
    canWithdraw: false,
  };
}

// ---------------------------------------------------------------- failure and recovery

export interface RecoveryAction {
  /** What the button does: continue a broken-off run, or run the analysis again. */
  kind: "retry" | "restart";
  label: string;
}

/**
 * The recovery the page offers for the last failure. "resubmit" has no button of its own: the
 * review is still open, so the user sends the decision again in the form below.
 */
export function recoveryAction(
  failure: Pick<FailureInfo, "retry_action" | "error_code">,
  can: Pick<AllowedActions, "retry" | "restart"> | null | undefined,
): RecoveryAction | null {
  if (failure.retry_action === "retry" && can?.retry) {
    return {
      kind: "retry",
      label: failure.error_code === "interrupted" ? "Resume" : "Continue from this step",
    };
  }
  if (failure.retry_action === "restart" && can?.restart) {
    return { kind: "restart", label: "Check again from the start" };
  }
  return null;
}

/**
 * The failure as a run, so <RunProgress> can draw it: the steps the server saved stay as
 * finished, and the step that was running carries the message (and Retry, when retryable).
 */
export function failureAsRun(failure: FailureInfo): Run {
  const progress = [...(failure.preserved ?? [])];
  if (failure.failed_step) progress.push(`${failure.failed_step}…`);
  return {
    id: failure.run_id,
    kind: failure.kind,
    subject: "",
    status: failure.error_code === "interrupted" ? "interrupted" : "failed",
    progress,
    result: null,
    error_code: failure.error_code,
    error_message: failure.message || null,
    retryable: failure.retryable,
    created_at: null,
    finished_at: failure.failed_at ?? null,
    deduplicated: false,
  };
}

// ---------------------------------------------------------------- small formatters

const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** "2 Dec 2026, 09:14" in the viewer's time zone; "" for a missing or unreadable date. */
export function formatDateTime(value: string | Date | null | undefined): string {
  if (!value) return "";
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? "" : DATE_TIME.format(date);
}

export function formatMoney(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined) return "—";
  try {
    return new Intl.NumberFormat("en-GB", {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${amount} ${currency}`;
  }
}
