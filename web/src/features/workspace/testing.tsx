// What: helpers for the job workspace's component tests: a fake API behind the shared client
//       (routes by "METHOD path-template", records every call), a renderer with a signed-in
//       user, and one fixture snapshot per stage of the journey.
// Why: the page is drawn from the snapshot alone, so a fixture per stage is the whole input of
//      a test — the same objects the API returns (tests/test_api_journey.py), typed by the
//      generated schema.
// Used by: src/features/workspace/*.test.tsx.

import type { RenderResult } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { UserContext } from "@/hooks/useSession";
import { api, type RunOut } from "@/lib/api";
import { apiError, makeRun, okResult } from "@/test/fixtures";
import { renderWithProviders, type ProviderOptions } from "@/test/render";

import type {
  ClaimView,
  DraftRevision,
  DraftsIn,
  DraftRevisionSummary,
  FailureInfo,
  FitView,
  JobDetail,
  RequirementFit,
  Snapshot,
} from "./types";
import { NO_ACTIONS } from "./types";

// jsdom has no `document.fonts`; Mantine's autosizing <Textarea> listens on it.
if (typeof document !== "undefined" && !("fonts" in document)) {
  Object.defineProperty(document, "fonts", {
    configurable: true,
    value: { addEventListener: () => undefined, removeEventListener: () => undefined },
  });
}

export interface FakeCall {
  method: string;
  path: string;
  body?: unknown;
  params?: {
    path?: Record<string, unknown>;
    query?: Record<string, unknown>;
    header?: Record<string, unknown>;
  };
}

type Handler = (call: FakeCall) => unknown;

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;

/**
 * Installs the handlers. A handler returns the response body, or throws an `ApiError`
 * (`apiError(409, { code: … })`). A call without a handler answers 404.
 */
export function serveApi(routes: Record<string, Handler>): FakeCall[] {
  const calls: FakeCall[] = [];
  for (const method of METHODS) {
    const answer = async (path: string, init?: Omit<FakeCall, "method" | "path">) => {
      const call: FakeCall = { method, path, body: init?.body, params: init?.params };
      calls.push(call);
      const handler = routes[`${method} ${path}`];
      if (!handler) throw apiError(404, { message: `No handler for ${method} ${path}` });
      return okResult(await handler(call));
    };
    const spy = vi.spyOn(api, method) as unknown as { mockImplementation: (fn: unknown) => void };
    spy.mockImplementation(answer);
  }
  return calls;
}

export function callsTo(calls: FakeCall[], method: string, path: string): FakeCall[] {
  return calls.filter((call) => call.method === method && call.path === path);
}

export const TEST_USER = { id: 7, email: "ada@example.com", display_name: "Ada Example" };

/** Renders inside the app's providers with a signed-in user (`useUser()` works). */
export function renderSignedIn(ui: ReactElement, options: ProviderOptions = {}): RenderResult {
  return renderWithProviders(
    <UserContext.Provider value={TEST_USER}>{ui}</UserContext.Provider>,
    options,
  );
}

// ---------------------------------------------------------------- paths

export const JOB_ID = 3;
const JOB = "/api/v1/jobs/{job_id}";
export const PATHS = {
  job: JOB,
  workflow: `${JOB}/workflow`,
  start: `${JOB}/workflow/start`,
  retry: `${JOB}/workflow/retry`,
  fitReview: `${JOB}/workflow/fit-review`,
  claimReview: `${JOB}/workflow/claim-review`,
  draftReview: `${JOB}/workflow/draft-review`,
  drafts: `${JOB}/drafts`,
  preview: `${JOB}/drafts/preview`,
  approve: `${JOB}/drafts/{revision_id}/approve`,
  export: `${JOB}/drafts/{revision_id}/export`,
  text: `${JOB}/drafts/{revision_id}/text`,
  rate: `${JOB}/drafts/{revision_id}/ratings`,
  ratings: `${JOB}/ratings`,
  approval: `${JOB}/approval`,
  apply: `${JOB}/apply`,
  company: `${JOB}/company`,
  salary: `${JOB}/salary`,
  history: `${JOB}/history`,
  onboarding: "/api/v1/profile/onboarding",
  run: "/api/v1/runs/{run_id}",
} as const;

// ---------------------------------------------------------------- builders

export const MET: RequirementFit = {
  id: "R1",
  text: "Python",
  category: "skill",
  importance: "must",
  status: "met",
  explanation: "Your CV shows three years of Python.",
  honest_positioning: null,
  evidence: [
    {
      chunk_id: "synthetic_cv.md#0",
      doc_name: "synthetic_cv.md",
      snippet: "Built data pipelines in Python for three years.",
      relevance: 0.91,
    },
  ],
};

export const PARTIAL: RequirementFit = {
  id: "R2",
  text: "Built a RAG chatbot",
  category: "experience",
  importance: "nice",
  status: "partial",
  explanation: "A project used retrieval, but not in production.",
  honest_positioning: "Describe the DocuMind project as a prototype.",
  evidence: [
    {
      chunk_id: "documind_project.md#0",
      doc_name: "documind_project.md",
      snippet: "DocuMind: a retrieval chatbot over PDF manuals.",
      relevance: 0.74,
    },
  ],
};

export const GAP: RequirementFit = {
  id: "R3",
  text: "Kubernetes",
  category: "skill",
  importance: "must",
  status: "missing",
  explanation: "Nothing in your documents mentions Kubernetes.",
  honest_positioning: "Say that you have used Docker and are learning Kubernetes.",
  evidence: [],
};

export function makeFit(overrides: Partial<FitView> = {}): FitView {
  return {
    score: 57,
    band: "weak",
    strengths_summary: "Strong Python background; container orchestration is missing.",
    red_flags: [],
    questions_to_ask_employer: ["How large is the platform team?"],
    requirements: [MET, PARTIAL, GAP],
    gaps: ["R2", "R3"],
    counts: { met: 1, partial: 1, missing: 1, must_gaps: 1 },
    extra_context: null,
    search_rounds: 0,
    ...overrides,
  };
}

export const BACKED_CLAIM: ClaimView = {
  id: "C1",
  text: "Three years of professional Python experience.",
  supported: true,
  user_decision: "pending",
  kept: true,
  evidence: MET.evidence,
};

export const SECOND_CLAIM: ClaimView = {
  id: "C2",
  text: "Built DocuMind, a retrieval chatbot over PDF manuals.",
  supported: true,
  user_decision: "pending",
  kept: true,
  evidence: PARTIAL.evidence,
};

export const UNBACKED_CLAIM: ClaimView = {
  id: "C3",
  text: "Led a team of five engineers.",
  supported: false,
  user_decision: "pending",
  kept: true,
  evidence: [],
};

export const CLAIMS: ClaimView[] = [BACKED_CLAIM, SECOND_CLAIM, UNBACKED_CLAIM];

export function makeRevision(overrides: Partial<DraftRevision> = {}): DraftRevision {
  return {
    revision_id: "rev-1",
    version: 1,
    is_user_edited: false,
    created_at: "2026-12-02T08:00:00Z",
    approved: false,
    cv_bullets: ["Built data pipelines in Python.", "Prototyped a retrieval chatbot."],
    cover_letter: {
      recipient_company: "Lumen Health",
      recipient_department: null,
      recipient_city_country: "Berlin, Germany",
      recipient_name: null,
      subject: "Application: Junior AI Engineer – Lumen Health",
      salutation: "Dear Hiring Team,",
      body_paragraphs: [
        "I have three years of professional Python experience.",
        "I built DocuMind, a retrieval chatbot over PDF manuals.",
      ],
      closing: "Kind regards,",
      sender_name: "Ada Example",
    },
    provenance: {
      model: "offline/stand-in",
      provider: "offline",
      prompt_release: "2026-12-01.2",
      run_action: "draft",
    },
    ...overrides,
  };
}

function summary(revision: DraftRevision): DraftRevisionSummary {
  return {
    revision_id: revision.revision_id,
    version: revision.version,
    is_user_edited: revision.is_user_edited,
    created_at: revision.created_at,
    approved: revision.approved,
  };
}

export function makeSnapshot(overrides: Partial<Snapshot> = {}): Snapshot {
  return {
    job_id: JOB_ID,
    title: "Junior AI Engineer",
    company: "Lumen Health",
    status: "saved",
    stage: "not_started",
    pending: null,
    posting: null,
    warnings: [],
    errors: [],
    fit: null,
    review_action: null,
    claims: [],
    claims_reviewed: false,
    new_facts: [],
    current_draft: null,
    revisions: [],
    fact_check: { status: "not_run", issues: [], message: "", judge_reason: "" },
    approval: { status: "none" },
    learned_rules: [],
    learning_skipped: false,
    last_failure: null,
    latest_run: null,
    can: { ...NO_ACTIONS },
    ...overrides,
  };
}

export function makeJob(overrides: Partial<JobDetail> = {}): JobDetail {
  return {
    id: JOB_ID,
    title: "Junior AI Engineer",
    company: "Lumen Health",
    company_known: true,
    status: "saved",
    stage: "not_started",
    waiting_for_you: false,
    notes: "",
    raw_text: "Junior AI Engineer at Lumen Health. Requirements: Python, Kubernetes.",
    status_source: "manual",
    url: "https://jobs.example.com/postings/42",
    updated_at: "2026-12-02T08:00:00Z",
    work_mode: "unknown",
    ...overrides,
  };
}

export function makeFailure(overrides: Partial<FailureInfo> = {}): FailureInfo {
  return {
    run_id: "run-failed",
    kind: "analyse_fit",
    error_code: "ai_service_unavailable",
    message: "The AI service is busy, please retry.",
    failed_step: "Extracting the requirements",
    preserved: ["Posting read"],
    retryable: true,
    retry_safe: true,
    retry_action: "retry",
    failed_at: "2026-12-02T08:05:00Z",
    ...overrides,
  };
}

// ---------------------------------------------------------------- one snapshot per stage

const POSTING = {
  title: "Junior AI Engineer",
  company: "Lumen Health",
  location: "Berlin, Germany",
  remote_policy: "hybrid",
  seniority: "junior",
  visa_sponsorship: "unknown",
  summary: "Build retrieval features for clinical documentation.",
  language_requirements: [],
};

const REVIEWED_CLAIMS: ClaimView[] = [
  { ...BACKED_CLAIM, user_decision: "approved", kept: true },
  { ...SECOND_CLAIM, user_decision: "removed", kept: false },
  {
    ...UNBACKED_CLAIM,
    text: "Mentored two junior engineers on Python code reviews.",
    user_decision: "edited",
    kept: true,
  },
];

const FIRST = makeRevision();
const SECOND = makeRevision({
  revision_id: "rev-2",
  version: 2,
  is_user_edited: true,
  created_at: "2026-12-02T09:00:00Z",
  provenance: {},
  cover_letter: {
    ...FIRST.cover_letter,
    body_paragraphs: [...FIRST.cover_letter.body_paragraphs, "I can start in January."],
  },
});
const THIRD = makeRevision({
  ...SECOND,
  revision_id: "rev-3",
  version: 3,
  created_at: "2026-12-02T10:00:00Z",
  cover_letter: {
    ...SECOND.cover_letter,
    body_paragraphs: [...SECOND.cover_letter.body_paragraphs, "I am happy to relocate."],
  },
});

export const REVISIONS = { first: FIRST, second: SECOND, third: THIRD };

const draftBase = {
  posting: POSTING,
  fit: makeFit(),
  review_action: "continue",
  claims: REVIEWED_CLAIMS,
  claims_reviewed: true,
  new_facts: ["Mentored two junior engineers on Python code reviews."],
} satisfies Partial<Snapshot>;

export const STAGES = {
  /** Nothing ran yet: the page offers "Check my fit". */
  notStarted: (): Snapshot => makeSnapshot({ can: { ...NO_ACTIONS, start: true } }),

  /** The fit check is running (also what a reload shows while it works). */
  running: (): Snapshot =>
    makeSnapshot({
      can: { ...NO_ACTIONS, start: true },
      latest_run: makeRun({
        id: "run-live",
        kind: "analyse_fit",
        subject: `job:${JOB_ID}`,
        status: "running",
        progress: ["Read the posting: Junior AI Engineer", "Extracting the requirements…"],
      }),
    }),

  fitReview: (): Snapshot =>
    makeSnapshot({
      stage: "fit_review",
      posting: POSTING,
      fit: makeFit(),
      pending: {
        kind: "fit_review",
        title: "Review the fit",
        instructions: "Check the requirements, the evidence from your documents and the gaps.",
        options: ["continue", "add_context", "stop"],
      },
      can: { ...NO_ACTIONS, fit_review: true },
    }),

  claimReview: (): Snapshot =>
    makeSnapshot({
      stage: "claim_check",
      posting: POSTING,
      fit: makeFit(),
      review_action: "continue",
      claims: CLAIMS,
      pending: {
        kind: "claim_check",
        title: "Check the claims about you",
        instructions: "Approve, reword or reject each statement.",
        options: ["approve", "edit", "reject"],
        claim_ids: CLAIMS.map((claim) => claim.id),
      },
      can: { ...NO_ACTIONS, claim_review: true },
    }),

  /** Drafts written and fact-checked; waiting at the draft review. */
  draftChecked: (): Snapshot =>
    makeSnapshot({
      ...draftBase,
      stage: "draft_review",
      current_draft: FIRST,
      revisions: [summary(FIRST)],
      fact_check: {
        status: "passed",
        judge_reason: "",
        issues: [],
        message: "Fact check passed: every statement is backed by a claim.",
      },
      pending: {
        kind: "draft_review",
        title: "Review the drafts",
        instructions: "Edit the CV bullets and the cover letter if you like.",
        options: ["accept", "regenerate"],
        revision_id: FIRST.revision_id,
      },
      can: { ...NO_ACTIONS, draft_review: true, edit_drafts: true },
    }),

  draftIssues: (): Snapshot => ({
    ...STAGES.draftChecked(),
    fact_check: {
      status: "issues",
      judge_reason: "",
      message: "The fact check found 1 statement(s) no approved claim backs.",
      issues: [
        {
          quote: "I led the migration to Kubernetes.",
          reason: "No approved claim mentions Kubernetes.",
        },
      ],
    },
  }),

  draftNotFactChecked: (): Snapshot => ({
    ...STAGES.draftChecked(),
    fact_check: {
      status: "unavailable",
      judge_reason: "",
      issues: [],
      message: "The fact check could not run. Please read the drafts carefully.",
    },
  }),

  /** Accepted: revision 2 (edited by the user) is the approved, newest revision. */
  approved: (): Snapshot => {
    const approved = { ...SECOND, approved: true };
    return makeSnapshot({
      ...draftBase,
      stage: "finished",
      current_draft: approved,
      revisions: [summary(approved), summary(FIRST)],
      fact_check: { status: "passed", issues: [], message: "Fact check passed.", judge_reason: "" },
      approval: {
        status: "approved",
        approved_revision_id: "rev-2",
        approved_version: 2,
        approved_at: "2026-12-02T09:05:00Z",
        current_revision_id: "rev-2",
      },
      can: { ...NO_ACTIONS, edit_drafts: true, export_final: true, mark_applied: true },
    });
  },

  /** Edited after approval: revision 2 is approved, revision 3 needs review. */
  editedAfterApproval: (): Snapshot =>
    makeSnapshot({
      ...draftBase,
      stage: "finished",
      current_draft: THIRD,
      revisions: [summary(THIRD), summary({ ...SECOND, approved: true }), summary(FIRST)],
      fact_check: { status: "passed", issues: [], message: "Fact check passed.", judge_reason: "" },
      approval: {
        status: "needs_review",
        approved_revision_id: "rev-2",
        approved_version: 2,
        approved_at: "2026-12-02T09:05:00Z",
        current_revision_id: "rev-3",
      },
      can: { ...NO_ACTIONS, edit_drafts: true, approve: true },
    }),

  /** A provider outage mid-analysis: the run can be continued from the failed step. */
  failedRetryable: (): Snapshot =>
    makeSnapshot({
      stage: "interrupted",
      posting: POSTING,
      last_failure: makeFailure(),
      latest_run: makeRun({
        id: "run-failed",
        kind: "analyse_fit",
        subject: `job:${JOB_ID}`,
        status: "failed",
        progress: ["Posting read", "Extracting the requirements…"],
        error_code: "ai_service_unavailable",
        error_message: "The AI service is busy, please retry.",
        retryable: true,
        finished_at: "2026-12-02T08:05:00Z",
      }),
      can: { ...NO_ACTIONS, retry: true },
    }),

  /** The posting was rejected: retrying unchanged can't help; only a restart is offered. */
  failedNotRetryable: (): Snapshot =>
    makeSnapshot({
      stage: "failed",
      errors: ["This doesn't look like a job posting."],
      last_failure: makeFailure({
        error_code: "input_blocked",
        message: "This doesn't look like a job posting.",
        failed_step: "Reading the posting",
        preserved: [],
        retryable: false,
        retry_safe: false,
        retry_action: "restart",
      }),
      latest_run: makeRun({
        id: "run-failed",
        kind: "analyse_fit",
        subject: `job:${JOB_ID}`,
        status: "failed",
        progress: ["Reading the posting…"],
        error_code: "input_blocked",
        error_message: "This doesn't look like a job posting.",
        retryable: false,
      }),
      can: { ...NO_ACTIONS, restart: true },
    }),

  /** The server restarted while a fit decision was being applied: the review is still open. */
  interrupted: (): Snapshot => ({
    ...STAGES.fitReview(),
    last_failure: makeFailure({
      run_id: "run-cut",
      kind: "fit_review",
      error_code: "interrupted",
      message: "This was interrupted by a restart. Please try again.",
      failed_step: "",
      preserved: [],
      retryable: true,
      retry_safe: true,
      retry_action: "resubmit",
    }),
    latest_run: makeRun({
      id: "run-cut",
      kind: "fit_review",
      subject: `job:${JOB_ID}`,
      status: "interrupted",
      error_code: "interrupted",
      error_message: "This was interrupted by a restart. Please try again.",
      retryable: true,
    }),
  }),
} as const;

export function startedRun(overrides: Partial<RunOut> = {}): RunOut {
  return makeRun({
    id: "run-new",
    kind: "analyse_fit",
    subject: `job:${JOB_ID}`,
    status: "running",
    progress: ["Reading the posting…"],
    ...overrides,
  });
}

/** The reads every stage of the page makes, answered from one snapshot. */
/** What POST /drafts/preview answers: the letter's parts in the PDF's order. */
export function letterPreviewOf(call: FakeCall) {
  const letter = (call.body as { cover_letter: DraftsIn["cover_letter"] }).cover_letter;
  return {
    blocks: [
      { kind: "name", text: "Ada Example" },
      { kind: "recipient", text: letter.recipient_company },
      { kind: "subject", text: letter.subject },
      { kind: "salutation", text: letter.salutation },
      ...letter.body_paragraphs.map((text) => ({ kind: "body", text })),
      { kind: "closing", text: letter.closing },
    ],
    bold: ["name", "subject"],
    layout: {
      block_gap_pt: 12,
      body_pt: 11,
      contact_pt: 9,
      line_spacing: 1.4,
      margin_cm: 2.5,
      name_pt: 16,
      paragraph_gap_pt: 8,
    },
  };
}

export function workspaceRoutes(
  snapshot: Snapshot | (() => Snapshot),
  extra: Record<string, Handler> = {},
): Record<string, Handler> {
  const read = (): Snapshot => (typeof snapshot === "function" ? snapshot() : snapshot);
  return {
    [`GET ${PATHS.workflow}`]: () => read(),
    [`GET ${PATHS.job}`]: () => makeJob({ status: read().status, stage: read().stage }),
    [`GET ${PATHS.onboarding}`]: () => ({ is_ready: true, message: "", next_step: null }),
    [`GET ${PATHS.drafts}`]: () => Object.values(REVISIONS),
    [`GET ${PATHS.ratings}`]: () => [],
    [`POST ${PATHS.preview}`]: (call) => letterPreviewOf(call),
    [`GET ${PATHS.run}`]: (call) => {
      const latest = read().latest_run;
      if (latest && latest.id === call.params?.path?.run_id) return latest;
      throw apiError(404);
    },
    ...extra,
  };
}
