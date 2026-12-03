import { describe, expect, it } from "vitest";

import { explainFailure, isStaleStateCode } from "./errors";
import {
  approvalView,
  claimDecisions,
  countsSummary,
  currentStep,
  editorValueOf,
  evidenceIncomplete,
  failureAsRun,
  groupRequirements,
  initialClaimChoices,
  isDirty,
  isEditorValue,
  journeySteps,
  keptCount,
  letterText,
  mustGapsSummary,
  nextHint,
  recoveryAction,
  runTitle,
  sectionOf,
  splitParagraphs,
  toDraftsIn,
} from "./model";
import {
  CLAIMS,
  GAP,
  makeFailure,
  makeFit,
  makeSnapshot,
  MET,
  PARTIAL,
  REVISIONS,
  STAGES,
} from "./testing";
import { NO_ACTIONS } from "./types";

describe("the journey", () => {
  it.each([
    ["notStarted", "posting"],
    ["running", "posting"],
    ["fitReview", "fit"],
    ["interrupted", "fit"],
    ["claimReview", "claims"],
    ["draftChecked", "draft"],
    ["draftNotFactChecked", "draft"],
    ["editedAfterApproval", "draft"],
    ["approved", "approved"],
    ["failedRetryable", "posting"],
    ["failedNotRetryable", "posting"],
  ] as const)("%s stands at the %s step", (stage, step) => {
    expect(currentStep(STAGES[stage]())).toBe(step);
  });

  it("marks earlier steps done, the current one current, later ones upcoming", () => {
    const steps = journeySteps(STAGES.claimReview());
    expect(steps.map((s) => [s.key, s.state])).toEqual([
      ["posting", "done"],
      ["fit", "done"],
      ["claims", "current"],
      ["draft", "upcoming"],
      ["approved", "upcoming"],
    ]);
    // Only steps with something saved can be opened.
    expect(steps.filter((s) => s.available).map((s) => s.key)).toEqual([
      "posting",
      "fit",
      "claims",
    ]);
  });

  it("shows an approved letter as the finished end of the journey", () => {
    const steps = journeySteps(STAGES.approved());
    expect(steps.every((s) => s.state === "done")).toBe(true);
    // After a later edit the approval step is open again.
    const edited = journeySteps(STAGES.editedAfterApproval());
    expect(edited.find((s) => s.key === "draft")?.state).toBe("current");
    expect(edited.find((s) => s.key === "approved")?.state).toBe("upcoming");
  });

  it("opens the draft section for the approved step", () => {
    expect(sectionOf("approved")).toBe("draft");
    expect(sectionOf("fit")).toBe("fit");
  });

  it("keeps a job that was stopped at the fit review on the fit step", () => {
    const stopped = makeSnapshot({ stage: "finished", review_action: "stop", fit: makeFit() });
    expect(currentStep(stopped)).toBe("fit");
    expect(nextHint(stopped, false)).toMatch(/isn't a fit/);
  });

  it("says what happens next in every state", () => {
    expect(nextHint(STAGES.notStarted(), false)).toMatch(/check how your documents match/);
    expect(nextHint(STAGES.notStarted(), true)).toMatch(/updates by itself/);
    expect(nextHint(STAGES.fitReview(), false)).toMatch(/decide whether to continue/);
    expect(nextHint(STAGES.claimReview(), false)).toMatch(/approve, edit or reject each claim/);
    expect(nextHint(STAGES.draftChecked(), false)).toMatch(/approve the revision/);
    expect(nextHint(STAGES.approved(), false)).toMatch(/^Approved\./);
    expect(nextHint(STAGES.editedAfterApproval(), false)).toMatch(/edited after approving/);
    expect(nextHint(STAGES.failedRetryable(), false)).toMatch(/Resume/);
  });

  it("names a run by what it does", () => {
    expect(runTitle("analyse_fit")).toBe("Checking your fit");
    expect(runTitle("claim_review")).toBe("Writing your drafts");
    expect(runTitle("something_new")).toBe("Working");
  });
});

describe("requirement ↔ evidence ↔ gap", () => {
  it("groups requirements with gaps first and keeps evidence and gap notes on each row", () => {
    const groups = groupRequirements(makeFit());
    expect(groups.map((g) => [g.status, g.heading, g.items.map((r) => r.id)])).toEqual([
      ["missing", "Not found in your documents", ["R3"]],
      ["partial", "Partly covered", ["R2"]],
      ["met", "Met", ["R1"]],
    ]);
    const [missing, partial, met] = groups;
    expect(missing?.items[0]?.evidence).toEqual([]);
    expect(missing?.items[0]?.honest_positioning).toMatch(/Docker/);
    expect(partial?.items[0]?.evidence?.[0]?.doc_name).toBe("documind_project.md");
    expect(met?.items[0]?.evidence?.[0]?.chunk_id).toBe("synthetic_cv.md#0");
  });

  it("puts must-haves before nice-to-haves inside a group", () => {
    const nice = { ...GAP, id: "R4", text: "Terraform", importance: "nice" as const };
    const groups = groupRequirements(
      makeFit({ requirements: [nice, MET, GAP], gaps: ["R4", "R3"] }),
    );
    expect(groups[0]?.items.map((r) => r.id)).toEqual(["R3", "R4"]);
  });

  it("filters to the gaps the API lists", () => {
    const groups = groupRequirements(makeFit(), "gaps");
    expect(groups.flatMap((g) => g.items.map((r) => r.id))).toEqual(["R3", "R2"]);
    expect(groupRequirements(makeFit({ requirements: [MET], gaps: [] }), "gaps")).toEqual([]);
  });

  it("summarises the counts with the score, never a bare number", () => {
    expect(countsSummary(makeFit())).toBe("1 met · 1 partly met · 1 not found in your documents");
    expect(mustGapsSummary(makeFit())).toBe("1 must-have is not fully met.");
    expect(
      mustGapsSummary(makeFit({ counts: { met: 3, partial: 0, missing: 0, must_gaps: 0 } })),
    ).toBeNull();
  });

  it("flags evidence as incomplete when nothing was found, or when the API says so", () => {
    expect(evidenceIncomplete(makeFit())).toBe(false);
    const nothing = makeFit({ requirements: [GAP, { ...MET, evidence: [] }] });
    expect(evidenceIncomplete(nothing)).toBe(true);
    // A future flag on the fit view is honoured without a code change.
    const flagged = { ...makeFit(), retrieval_degraded: true };
    expect(evidenceIncomplete(flagged)).toBe(true);
  });
});

describe("claim decisions", () => {
  it("keeps backed claims and leaves out unbacked ones until the user decides", () => {
    const choices = initialClaimChoices(CLAIMS);
    expect(choices.C1?.action).toBe("approve");
    expect(choices.C3?.action).toBe("reject");
    expect(keptCount(CLAIMS, choices)).toBe(2);
  });

  it("sends one decision per claim; the wording only for an edit", () => {
    const choices = initialClaimChoices(CLAIMS);
    choices.C2 = { action: "reject", text: "ignored" };
    choices.C3 = { action: "edit", text: "  Mentored two junior engineers.  " };
    expect(claimDecisions(CLAIMS, choices)).toEqual([
      { id: "C1", action: "approve" },
      { id: "C2", action: "reject" },
      { id: "C3", action: "edit", text: "Mentored two junior engineers." },
    ]);
  });

  it("rejects a claim that has no choice at all", () => {
    expect(claimDecisions(CLAIMS, {})).toEqual(CLAIMS.map((c) => ({ id: c.id, action: "reject" })));
  });
});

describe("the draft editor's text", () => {
  const base = editorValueOf(REVISIONS.first);

  it("round-trips a revision without changing it", () => {
    expect(base.body).toBe(
      "I have three years of professional Python experience.\n\nI built DocuMind, a retrieval chatbot over PDF manuals.",
    );
    const body = toDraftsIn(base);
    expect(body.cv_bullets).toEqual(REVISIONS.first.cv_bullets);
    expect(body.cover_letter.body_paragraphs).toEqual(REVISIONS.first.cover_letter.body_paragraphs);
    expect(body.cover_letter.recipient_department).toBeNull();
    // The names the form doesn't show are left to the server.
    expect(body.cover_letter).not.toHaveProperty("sender_name");
    expect(isDirty(base, base)).toBe(false);
  });

  it("splits paragraphs on empty lines and drops empty bullets", () => {
    expect(splitParagraphs("One.\n\n\n  Two,\nstill two.\n \nThree.")).toEqual([
      "One.",
      "Two,\nstill two.",
      "Three.",
    ]);
    expect(toDraftsIn({ ...base, bullets: "a\n\n  b  \n" }).cv_bullets).toEqual(["a", "b"]);
  });

  it("treats whitespace-only differences as unchanged and real edits as dirty", () => {
    expect(isDirty({ ...base, body: `${base.body}\n\n  ` }, base)).toBe(false);
    expect(isDirty({ ...base, body: `${base.body}\n\nI can start in January.` }, base)).toBe(true);
    expect(isDirty({ ...base, subject: "Application" }, base)).toBe(true);
  });

  it("accepts only a stored draft that still has the editor's shape", () => {
    expect(isEditorValue(base)).toBe(true);
    expect(isEditorValue({ ...base, body: 3 })).toBe(false);
    expect(isEditorValue({ body: "x" })).toBe(false);
    expect(isEditorValue(null)).toBe(false);
  });

  it("renders the letter as running text for comparing revisions", () => {
    expect(letterText(REVISIONS.first.cover_letter).split("\n\n")).toEqual([
      "Application: Junior AI Engineer – Lumen Health",
      "Dear Hiring Team,",
      "I have three years of professional Python experience.",
      "I built DocuMind, a retrieval chatbot over PDF manuals.",
      "Kind regards,",
    ]);
  });
});

describe("approval bound to a revision", () => {
  it("has nothing to approve without a draft", () => {
    const view = approvalView(STAGES.fitReview());
    expect(view).toMatchObject({ kind: "no_draft", canApprove: false, canUseApproval: false });
  });

  it("at the draft review: approving goes through the workflow, nothing is final yet", () => {
    const view = approvalView(STAGES.draftChecked());
    expect(view).toMatchObject({
      kind: "not_approved",
      canApprove: true,
      approveVia: "draft_review",
      canUseApproval: false,
      canWithdraw: false,
      badge: "Not approved yet",
    });
  });

  it("approved: the badge names the revision and the approval can be used", () => {
    const view = approvalView(STAGES.approved());
    expect(view).toMatchObject({
      kind: "approved",
      badge: "Approved · revision 2",
      approvedVersion: 2,
      canApprove: false,
      canUseApproval: true,
      canWithdraw: true,
    });
  });

  it("edited after approval: says which revision is approved and which needs review", () => {
    const view = approvalView(STAGES.editedAfterApproval());
    expect(view.kind).toBe("needs_review");
    expect(view.message).toBe(
      "You edited after approving — revision 2 is approved, revision 3 needs review.",
    );
    expect(view).toMatchObject({
      approvedVersion: 2,
      currentVersion: 3,
      canApprove: true,
      approveVia: "direct",
      canUseApproval: false,
    });
  });

  it("unsaved edits block everything that relies on a saved revision", () => {
    const approved = approvalView(STAGES.approved(), true);
    expect(approved.canUseApproval).toBe(false);
    expect(approved.message).toMatch(/unsaved edits/);
    const pending = approvalView(STAGES.editedAfterApproval(), true);
    expect(pending.canApprove).toBe(false);
  });

  it("never offers the approval when the server does not allow it", () => {
    const snapshot = { ...STAGES.approved(), can: { ...NO_ACTIONS } };
    expect(approvalView(snapshot).canUseApproval).toBe(false);
  });
});

describe("failure and recovery", () => {
  it("draws the failure as a run: saved steps finished, the failed step with the message", () => {
    const run = failureAsRun(makeFailure());
    expect(run).toMatchObject({
      id: "run-failed",
      status: "failed",
      progress: ["Posting read", "Extracting the requirements…"],
      error_message: "The AI service is busy, please retry.",
      retryable: true,
    });
    expect(failureAsRun(makeFailure({ error_code: "interrupted" })).status).toBe("interrupted");
  });

  it("offers the recovery the server names, only when the server allows it", () => {
    const can = { retry: true, restart: false };
    expect(recoveryAction(makeFailure(), can)).toEqual({
      kind: "retry",
      label: "Continue from this step",
    });
    expect(recoveryAction(makeFailure({ error_code: "interrupted" }), can)?.label).toBe("Resume");
    expect(
      recoveryAction(makeFailure({ retry_action: "restart" }), { retry: false, restart: true }),
    ).toEqual({ kind: "restart", label: "Check again from the start" });
    // A review that is still open is answered again in its own form.
    expect(recoveryAction(makeFailure({ retry_action: "resubmit" }), can)).toBeNull();
    expect(recoveryAction(makeFailure(), { retry: false, restart: false })).toBeNull();
    expect(recoveryAction(makeFailure({ retry_action: "none" }), can)).toBeNull();
  });

  it.each([
    ["budget_exceeded", /spending limit/i],
    ["deadline_exceeded", /took too long/i],
    ["ai_service_unavailable", /wasn't available/i],
    ["ai_rate_limited", /limiting requests/i],
    ["ai_output_invalid", /couldn't be used/i],
    ["input_blocked", /couldn't be processed/i],
    ["interrupted", /server restarted/i],
    ["setup_incomplete", /profile or documents/i],
  ])("explains %s in plain words", (code, title) => {
    const explanation = explainFailure(code);
    expect(explanation.title).toMatch(title);
    expect(explanation.advice.length).toBeGreaterThan(20);
  });

  it("tells the user that finished work is kept when a limit stopped the run", () => {
    for (const code of ["budget_exceeded", "deadline_exceeded", "ai_service_unavailable"]) {
      expect(explainFailure(code).advice).toMatch(/Finished steps are saved/);
    }
  });

  it("links to where a setup problem is fixed", () => {
    expect(explainFailure("ai_auth_failed").fix?.href).toBe("/settings");
    expect(explainFailure("setup_incomplete").fix?.href).toBe("/welcome");
    expect(explainFailure("budget_exceeded").fix).toBeUndefined();
  });

  it("falls back to a neutral explanation for a code it does not know", () => {
    expect(explainFailure("brand_new_code").title).toBe("This step didn't finish");
    expect(explainFailure(null).title).toBe("This step didn't finish");
  });

  it("knows which refusals mean the page is out of date", () => {
    for (const code of ["busy", "not_waiting", "stale_revision", "approval_required"]) {
      expect(isStaleStateCode(code)).toBe(true);
    }
    expect(isStaleStateCode("invalid_input")).toBe(false);
  });
});

describe("fixtures", () => {
  it("keep the partial requirement and the gap in the API's gap list", () => {
    expect(makeFit().gaps).toEqual([PARTIAL.id, GAP.id]);
  });
});
