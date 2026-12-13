// The job workspace (/board/<id>) in a real browser, against the real API in offline mode
// (deterministic AI stand-ins, synthetic persona documents): the principal journey of the
// product brief — check the fit, review requirement ↔ evidence ↔ gaps, correct one claim and
// reject another, edit the draft (restored after a refresh), save a revision, approve it,
// export it, edit again, and reload without a new model call. Also a run that fails, the
// 390 px layout, and a keyboard pass through the claim review. Saves screenshots in
// test-results/screenshots/workspace-*.png.
//
// Resume after a restart: the journey prints the job id and the id of its last run. After the
// services were restarted on the same data, run only the last test against that job:
//   E2E_WORKSPACE_JOB_ID=<id> E2E_WORKSPACE_RUN_ID=<run id> \
//     E2E_BASE_URL=http://127.0.0.1:3161 npx playwright test e2e/workspace.spec.ts -g "resume"
// With E2E_WORKSPACE_JOB_ID set, the tests that create data are skipped.

import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { expect, test, type Locator, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, ensureSignedIn, watchPage } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
// The repository root (for the synthetic persona and posting); set E2E_REPO_DIR when the web
// app runs from a copy outside the repository.
const REPO = process.env.E2E_REPO_DIR ?? join(__dirname, "..", "..");
const PERSONA_DIR = join(REPO, "data", "samples", "persona");
const PERSONA_FILES = [
  "alex_novak_cv.md",
  "alex_novak_brag_doc.md",
  "project_documind_readme.md",
  "project_shipcast_readme.md",
];
const POSTING_FILE = join(
  REPO,
  "data",
  "fixtures",
  "offline",
  "postings",
  "kranich_health_ai_engineer.md",
);

// The claim the user rewords and the one they reject (claims of the offline stand-in, found by
// their text so the test does not depend on their order).
const CLAIM_TO_CORRECT = "Completed 4 sprints of projects";
const CORRECTED_CLAIM = "Completed 4 sprints of AI engineering projects at Turing College";
const CLAIM_TO_REJECT = "Czech customer requests";
const FIRST_EDIT = "I can start in January.";
const SECOND_EDIT = "I am happy to relocate within Germany.";

const RESUME_JOB_ID = process.env.E2E_WORKSPACE_JOB_ID;
const RESUME_RUN_ID = process.env.E2E_WORKSPACE_RUN_ID;

interface RunOut {
  id: string;
  status: string;
  error_code?: string | null;
}

interface Snapshot {
  stage: string;
  latest_run: RunOut | null;
  approval: { status: string; approved_version?: number | null; approved_revision_id?: string };
  current_draft: { revision_id: string; version: number } | null;
}

/** Shared by the tests of this file, which run in order on one account. */
const journey: { jobId: number | null; lastRunId: string | null } = {
  jobId: RESUME_JOB_ID ? Number(RESUME_JOB_ID) : null,
  lastRunId: RESUME_RUN_ID ?? null,
};

test.describe.configure({ mode: "serial" });

// ---------------------------------------------------------------- API helpers (page session)

async function waitForRun(page: Page, run: RunOut): Promise<RunOut> {
  let current = run;
  for (let polls = 0; polls < 120 && ["queued", "running"].includes(current.status); polls += 1) {
    await page.waitForTimeout(250);
    const response = await page.request.get(`/api/v1/runs/${current.id}`);
    expect(response.ok(), "GET /api/v1/runs/{id}").toBe(true);
    current = (await response.json()) as RunOut;
  }
  return current;
}

async function snapshot(page: Page, jobId: number): Promise<Snapshot> {
  const response = await page.request.get(`/api/v1/jobs/${jobId}/workflow`);
  expect(response.ok(), "GET /api/v1/jobs/{id}/workflow").toBe(true);
  return (await response.json()) as Snapshot;
}

/** Profile and the synthetic persona documents, once per account. */
async function ensureProfileAndDocuments(page: Page): Promise<void> {
  const onboarding = await page.request.get("/api/v1/profile/onboarding");
  if (((await onboarding.json()) as { is_ready: boolean }).is_ready) return;
  const profile = await page.request.put("/api/v1/profile", {
    headers: CSRF,
    data: {
      name: "Alex Novak",
      email: "alex.novak@example.com",
      target_roles: ["AI Engineer"],
      seniority: "junior",
      locations: ["Berlin"],
      languages: ["English C1"],
    },
  });
  expect(profile.ok(), "PUT /api/v1/profile").toBe(true);
  const form = new FormData();
  for (const name of PERSONA_FILES) {
    const bytes = await readFile(join(PERSONA_DIR, name));
    form.append("files", new Blob([bytes], { type: "text/markdown" }), name);
  }
  const upload = await page.request.post("/api/v1/documents", { headers: CSRF, multipart: form });
  expect(upload.status(), "POST /api/v1/documents").toBe(202);
  const run = await waitForRun(page, (await upload.json()) as RunOut);
  expect(run.status, "the document upload run").toBe("succeeded");
}

async function addJob(page: Page, text: string): Promise<number> {
  const created = await page.request.post("/api/v1/jobs", { headers: CSRF, data: { text } });
  expect(created.status(), "POST /api/v1/jobs").toBe(201);
  return ((await created.json()) as { id: number }).id;
}

// ---------------------------------------------------------------- page helpers

async function openWorkspace(page: Page, jobId: number): Promise<void> {
  await page.goto(`/board/${jobId}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("workspace")).toBeVisible();
}

function step(page: Page, name: string): Locator {
  return page
    .getByRole("navigation", { name: "Application steps" })
    .getByRole("button", { name: new RegExp(`^Step \\d:\\s*${name}`) });
}

function claimCard(page: Page, text: string): Locator {
  // By the claim's own text: an evidence snippet of another claim may quote the same words.
  return page
    .locator("[data-claim-id]")
    .filter({ has: page.getByTestId("claim-original").filter({ hasText: text }) });
}

function letter(page: Page): Locator {
  return page.getByRole("textbox", { name: "Letter text" });
}

/** Types a new last paragraph into the letter, as a user would. */
async function appendParagraph(page: Page, text: string): Promise<void> {
  const field = letter(page);
  await field.focus();
  await field.evaluate((element: HTMLTextAreaElement) => {
    element.setSelectionRange(element.value.length, element.value.length);
  });
  await page.keyboard.type(`\n\n${text}`);
}

async function draftText(page: Page): Promise<string> {
  const bullets = await page
    .getByRole("textbox", { name: "Bullets tailored to this job" })
    .inputValue();
  return `${await letter(page).inputValue()}\n${bullets}`;
}

/** Every request that would start or continue a workflow step (a model call). */
function recordWorkflowWrites(page: Page): string[] {
  const writes: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && /\/workflow(\/|$)/.test(path)) writes.push(path);
  });
  return writes;
}

/** A full-page screenshot taken from the top (a focused section scrolls the page). */
async function shot(page: Page, name: string): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${SCREENSHOT_DIR}/${name}.png`, fullPage: true });
}

async function expectNoSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page must not scroll sideways").toBeLessThanOrEqual(0);
}

async function download(page: Page, button: Locator): Promise<Buffer> {
  const [file] = await Promise.all([page.waitForEvent("download"), button.click()]);
  const path = await file.path();
  return readFile(path);
}

// ---------------------------------------------------------------- tests

test("setup: a signed-in user with documents and a job added from pasted text", async ({
  page,
}) => {
  test.skip(Boolean(RESUME_JOB_ID), "resume mode: the job exists already");
  await ensureSignedIn(page);
  await ensureProfileAndDocuments(page);
  journey.jobId = await addJob(page, await readFile(POSTING_FILE, "utf8"));
  const snap = await snapshot(page, journey.jobId);
  expect(snap.stage).toBe("not_started");
  expect(snap.latest_run).toBeNull();
});

test("the principal journey: fit → claims → draft → approval → export, without a repeat model call", async ({
  page,
  baseURL,
}) => {
  test.skip(Boolean(RESUME_JOB_ID), "resume mode: the journey ran already");
  test.setTimeout(180_000);
  const jobId = journey.jobId;
  expect(jobId, "the setup test created a job").not.toBeNull();
  if (jobId === null) return;
  const problems = watchPage(page, baseURL ?? "");
  await ensureSignedIn(page);
  await openWorkspace(page, jobId);

  // Nothing ran yet: the page explains the check and offers one primary action.
  await expect(step(page, "Posting")).toHaveAttribute("aria-current", "step");
  await expect(page.getByText("What “Check my fit” does")).toBeVisible();
  await page.getByRole("button", { name: "Check my fit" }).click();

  // Fit review: summary with reasons, each requirement with its evidence, the gap named.
  const summary = page.getByTestId("fit-summary");
  await expect(summary).toBeVisible({ timeout: 60_000 });
  await expect(summary.getByRole("heading", { name: "Why this score" })).toBeVisible();
  await expect(page.getByTestId("fit-counts")).toContainText("not found in your documents");
  await expect(page.getByRole("heading", { level: 2, name: "Fit review" })).toBeFocused();

  const python = page.locator("[data-requirement-id]").filter({ hasText: "hands-on Python" });
  await expect(python).toHaveAttribute("data-status", "met");
  await expect(python.getByRole("list", { name: /Evidence/ })).toContainText(".md");

  const kubernetes = page.locator("[data-requirement-id]").filter({ hasText: "Kubernetes" });
  await expect(kubernetes).toHaveAttribute("data-status", "missing");
  await expect(kubernetes.getByTestId("gap")).toContainText("Not found in your documents");
  await expect(kubernetes.getByRole("button", { name: /Tell us about it/ })).toBeVisible();
  await shot(page, "workspace-fit-review");

  await page.getByRole("button", { name: "Continue to claim review" }).click();

  // Claim review, by keyboard: one claim reworded, one rejected; only kept claims are used.
  const form = page.getByTestId("claim-form");
  await expect(form).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Only approved claims go into your letter")).toBeVisible();
  const toCorrect = claimCard(page, CLAIM_TO_CORRECT);
  const toReject = claimCard(page, CLAIM_TO_REJECT);
  await expect(toCorrect.getByRole("radio", { name: "Approve" })).toBeChecked();

  await toCorrect.getByRole("radio", { name: "Approve" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(toCorrect.getByRole("radio", { name: "Edit" })).toBeChecked();
  await page.keyboard.press("Tab");
  const wording = toCorrect.getByRole("textbox", { name: /Your wording for claim/ });
  await expect(wording).toBeFocused();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(CORRECTED_CLAIM);
  await expect(toCorrect.getByTestId("claim-original")).toContainText("Original:");

  await toReject.getByRole("radio", { name: "Approve" }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(toReject.getByRole("radio", { name: "Reject" })).toBeChecked();
  await expect(toReject).toContainText("Rejected: this will not appear in your drafts.");
  await shot(page, "workspace-claim-review");

  const submit = page.getByRole("button", { name: /^Write my drafts from \d+ claims?$/ });
  await submit.focus();
  await page.keyboard.press("Enter");

  // Draft: written from the corrected claim, without the rejected one, fact-checked.
  await expect(page.getByRole("heading", { level: 2, name: "Your drafts" })).toBeVisible({
    timeout: 60_000,
  });
  await expect(page.getByTestId("fact-check")).toHaveAttribute("data-status", "passed");
  await expect(page.getByTestId("approval-badge")).toContainText("Not approved yet");
  const firstDraft = await draftText(page);
  expect(firstDraft).toContain("4 sprints of AI engineering projects at Turing College");
  expect(firstDraft).not.toContain(CLAIM_TO_REJECT);

  // The letter is laid out beside the editor and follows the edit once typing pauses.
  const preview = page.getByTestId("letter-preview");
  await expect(preview).toHaveAttribute("aria-live", "polite");
  await expect(preview.locator('[data-kind="body"]').first()).toBeVisible();

  // Edit the letter, refresh: the unsaved edit is restored and says so.
  await appendParagraph(page, FIRST_EDIT);
  await expect(page.getByTestId("draft-status")).toContainText("You have unsaved edits");
  await expect(preview).toContainText(FIRST_EDIT);
  await expect(letter(page)).toBeFocused();
  await page.waitForFunction(() =>
    Object.keys(window.localStorage).some((key) => key.startsWith("jc:draft:v1:")),
  );
  await page.reload();
  await expect(page.getByTestId("draft-restored")).toContainText("Unsaved changes restored");
  await expect(letter(page)).toHaveValue(new RegExp(`\\n\\n${FIRST_EDIT}$`));
  await shot(page, "workspace-draft-editor");

  // Save as a new revision, then approve exactly that revision.
  await page.getByRole("button", { name: "Save as new revision" }).click();
  await expect(page.getByTestId("draft-notice")).toContainText("Saved as revision 2.");
  await expect(page.getByTestId("current-revision")).toContainText("Revision 2");
  await page.getByRole("button", { name: "Approve revision 2" }).click();
  await expect(page.getByTestId("approval-badge")).toContainText("Approved · revision 2", {
    timeout: 60_000,
  });
  await expect(step(page, "Approved")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Mark as applied with this letter" }),
  ).toBeVisible();
  await shot(page, "workspace-approved");

  // Export the approved revision as final: a real PDF and a real Word file.
  const pdf = await download(page, page.getByRole("button", { name: "Download final PDF" }));
  expect(pdf.length).toBeGreaterThan(100);
  expect(pdf.subarray(0, 4).toString("latin1")).toBe("%PDF");
  const docx = await download(page, page.getByRole("button", { name: "Download final Word file" }));
  expect(docx.length).toBeGreaterThan(100);
  expect(docx.subarray(0, 2).toString("latin1")).toBe("PK");

  // Edit again: revision 3 needs review; what relies on the approval is withheld.
  await appendParagraph(page, SECOND_EDIT);
  await page.getByRole("button", { name: "Save as new revision" }).click();
  await expect(page.getByTestId("draft-notice")).toContainText(
    "Saved as revision 3. It needs your review: revision 2 is still the approved one.",
  );
  const needsReview = async (): Promise<void> => {
    await expect(page.getByTestId("approval-state")).toContainText(
      "You edited after approving — revision 2 is approved, revision 3 needs review.",
    );
    await expect(page.getByTestId("approval-badge")).toContainText(
      "Needs review · revision 2 is the approved one",
    );
    await expect(page.getByRole("button", { name: /Download final/ })).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "Mark as applied with this letter" }),
    ).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Approve revision 3" })).toBeEnabled();
  };
  await needsReview();

  // The server refuses the final letter for the unapproved revision too.
  const before = await snapshot(page, jobId);
  const newest = before.current_draft?.revision_id ?? "";
  const refused = await page.request.get(
    `/api/v1/jobs/${jobId}/drafts/${newest}/export?format=pdf&final=true`,
  );
  expect(refused.status(), "final export of the unapproved revision").toBe(409);

  // Reload: the same state, and no workflow step started again (no repeat model call).
  const writes = recordWorkflowWrites(page);
  await page.reload();
  await needsReview();
  await expect(letter(page)).toHaveValue(new RegExp(SECOND_EDIT));
  const after = await snapshot(page, jobId);
  expect(after.latest_run?.id, "the newest run on the job is the same").toBe(before.latest_run?.id);
  expect(writes, "workflow requests made by opening the page").toEqual([]);

  // The working copy of the approved revision can still be downloaded.
  const copy = await download(
    page,
    page.getByRole("button", { name: "Download revision 2 as PDF (working copy)" }),
  );
  expect(copy.subarray(0, 4).toString("latin1")).toBe("%PDF");

  journey.lastRunId = after.latest_run?.id ?? null;
  process.stdout.write(
    `[workspace e2e] resume with: E2E_WORKSPACE_JOB_ID=${jobId} E2E_WORKSPACE_RUN_ID=${journey.lastRunId}\n`,
  );
  test.info().annotations.push({ type: "job", description: `${jobId} run ${journey.lastRunId}` });
  problems.assertNone();
});

test("390 px: the workspace fits a phone screen", async ({ page }) => {
  test.skip(Boolean(RESUME_JOB_ID), "resume mode");
  const jobId = journey.jobId;
  if (jobId === null) throw new Error("the setup test created no job");
  await page.setViewportSize({ width: 390, height: 844 });
  await ensureSignedIn(page);
  await openWorkspace(page, jobId);
  await expect(page.getByTestId("approval-badge")).toBeVisible();
  await expectNoSidewaysScroll(page);
  await shot(page, "workspace-mobile");
});

test("a run that fails names the step, keeps what finished, and offers the right recovery", async ({
  page,
}) => {
  test.skip(Boolean(RESUME_JOB_ID), "resume mode");
  await ensureSignedIn(page);
  // Long enough to be accepted, but not a job posting: the input check refuses it.
  const notAPosting =
    "Hello there. ".repeat(40) +
    "We would like to order two pizzas with extra cheese for our office party on Friday " +
    "evening, delivered at 7pm. Please call when you arrive. Payment in cash. Thank you!";
  const jobId = await addJob(page, notAPosting);
  await openWorkspace(page, jobId);
  await page.getByRole("button", { name: "Check my fit" }).click();

  const failure = page.getByTestId("failure-panel");
  await expect(failure).toBeVisible({ timeout: 60_000 });
  await expect(failure).toHaveAttribute("data-error-code", "input_blocked");
  await expect(failure).toContainText("Reading the posting");
  // Not retryable: no retry beside the step; starting again is offered instead.
  await expect(failure.getByRole("button", { name: "Continue from this step" })).toHaveCount(0);
  await expect(page.getByText("The last check couldn't use this posting")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check again from the start" })).toBeVisible();
  await shot(page, "workspace-failure");
});

test("resume: after a restart the job shows the same state without starting a model call", async ({
  page,
  baseURL,
}) => {
  const jobId = journey.jobId;
  if (jobId === null) throw new Error("set E2E_WORKSPACE_JOB_ID, or run the journey first");
  const problems = watchPage(page, baseURL ?? "");
  await ensureSignedIn(page);
  const writes = recordWorkflowWrites(page);
  await openWorkspace(page, jobId);
  await expect(page.getByTestId("approval-state")).toContainText(
    "You edited after approving — revision 2 is approved, revision 3 needs review.",
  );
  await expect(page.getByTestId("current-revision")).toContainText("Revision 3");
  await expect(page.getByRole("button", { name: /Download final/ })).toHaveCount(0);
  await expect(letter(page)).toHaveValue(new RegExp(SECOND_EDIT));
  const snap = await snapshot(page, jobId);
  expect(snap.approval.status).toBe("needs_review");
  expect(snap.approval.approved_version).toBe(2);
  if (journey.lastRunId) {
    expect(snap.latest_run?.id, "no run was started since the journey").toBe(journey.lastRunId);
  }
  expect(writes, "workflow requests made by opening the page").toEqual([]);
  problems.assertNone();
});
