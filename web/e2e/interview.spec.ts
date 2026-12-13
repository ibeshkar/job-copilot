// Interview practice in a real browser, against the real API in offline mode (the deterministic
// interview coach of app/offline/coach.py). Saves screenshots in test-results/screenshots/interview-*.png.
//
// The journey: a job analysed through the API with the page's session → start → answer →
// feedback → next question → a typed answer and a reload: the same open question with the
// text kept → end → summary → rate → the finished interview is listed with its transcript.
// Then the narrow screen with the keyboard: a new interview, an answer sent with Ctrl+Enter.
//
// Each run of this file adds its own job (a fresh interview), so it can run again on the
// same stack.

import { expect, test, type APIResponse, type Locator, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, ensureSignedIn, watchPage } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
const API = "/api/v1";
// A demo posting offline mode can read (data/fixtures/offline/web.json).
const POSTING_URL = "https://careers.kranich-health.example/jobs/ai-engineer-python";
const ANSWER =
  "At DocuMind I built a RAG chatbot with LangChain and ChromaDB. I measured retrieval " +
  "quality with DeepEval every week and changed the chunking, which cut wrong answers by a third.";

const TERMINAL = new Set(["succeeded", "failed", "interrupted", "cancelled"]);

interface Run {
  id: string;
  status: string;
  error_message: string | null;
}

test.describe.configure({ mode: "serial" });

let jobId = 0;

async function ok(response: APIResponse, what: string): Promise<unknown> {
  expect(response.ok(), `${what}: ${response.status()} ${await response.text()}`).toBe(true);
  return response.json();
}

async function finishRun(page: Page, run: Run): Promise<void> {
  let current = run;
  for (let attempt = 0; attempt < 120 && !TERMINAL.has(current.status); attempt += 1) {
    await page.waitForTimeout(250);
    current = (await ok(await page.request.get(`${API}/runs/${current.id}`), "GET run")) as Run;
  }
  expect(current.status, `run ${current.id}: ${current.error_message ?? ""}`).toBe("succeeded");
}

/** A profile, the demo documents and a new job analysed up to the fit review. */
async function setUpJob(page: Page): Promise<number> {
  const documents = await ok(await page.request.get(`${API}/documents`), "GET documents");
  if (!Array.isArray(documents) || documents.length === 0) {
    const demo = (await ok(await page.request.get(`${API}/profile/demo`), "GET demo")) as {
      profile: unknown;
    };
    await ok(
      await page.request.put(`${API}/profile`, { headers: CSRF, data: demo.profile }),
      "PUT profile",
    );
    await finishRun(
      page,
      (await ok(
        await page.request.post(`${API}/documents/demo`, { headers: CSRF }),
        "POST demo documents",
      )) as Run,
    );
  }
  const job = (await ok(
    await page.request.post(`${API}/jobs`, { headers: CSRF, data: { url: POSTING_URL } }),
    "POST job",
  )) as { id: number };
  await finishRun(
    page,
    (await ok(
      await page.request.post(`${API}/jobs/${job.id}/workflow/start`, { headers: CSRF }),
      "start fit analysis",
    )) as Run,
  );
  return job.id;
}

function interview(page: Page): Locator {
  return page.getByTestId("interview");
}

function answerBox(page: Page): Locator {
  return page.getByRole("textbox", { name: "Your answer" });
}

async function openInterview(page: Page): Promise<void> {
  await page.goto(`/board/${jobId}/interview`);
  await expect(page.getByRole("heading", { level: 1, name: "Interview practice" })).toBeVisible();
}

/**
 * A picture of the whole page. The viewport is made as tall as the page for the shot, so the
 * fixed header, the sidebar and the message box stay where a user sees them (a plain
 * full-page capture paints them over the middle of a long page).
 */
async function wholePage(page: Page, name: string): Promise<void> {
  const size = page.viewportSize();
  if (size === null) throw new Error("The test needs a fixed viewport.");
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${SCREENSHOT_DIR}/${name}` });
  await page.setViewportSize(size);
}

async function expectNoSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page must not scroll sideways").toBeLessThanOrEqual(0);
}

test.describe("interview practice", () => {
  test("start → answer → feedback → next → reload resumes → end → summary → rate → listed", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    jobId = await setUpJob(page);
    const problems = watchPage(page, baseURL ?? "");
    await openInterview(page);

    // Not started: one primary action.
    await expect(interview(page)).toHaveAttribute("data-screen", "not_started");
    await expect(
      page.getByRole("heading", { name: "Practise the interview for this job" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "Start practice interview" }).click();

    // Question 1.
    const question = page.getByTestId("interview-question");
    await expect(question.getByRole("heading", { name: "Question 1 of 5" })).toBeVisible({
      timeout: 20_000,
    });
    await expect(interview(page)).toHaveAttribute("data-screen", "question");
    await expect(page.getByRole("progressbar", { name: "0 of 5 questions answered" })).toHaveCount(
      1,
    );
    await expect(interview(page)).toContainText("0 of 5 answered");
    await wholePage(page, "interview-question.png");

    // Answer → feedback.
    await answerBox(page).fill(ANSWER);
    await question.getByRole("button", { name: "Submit answer" }).click();
    const feedback = page.getByTestId("interview-feedback");
    await expect(
      feedback.getByRole("heading", { name: "Feedback on question 1 of 5" }),
    ).toBeVisible({ timeout: 20_000 });
    await expect(feedback.getByTestId("feedback-score")).toContainText(/Score: \d \/ 5/);
    await expect(feedback).toContainText(ANSWER.slice(0, 40)); // the answer that was scored
    await expect(feedback.locator("a")).toHaveCount(0); // coaching is plain text
    await wholePage(page, "interview-feedback.png");

    // Next question (already written by the scoring run: no request starts here).
    await feedback.getByRole("button", { name: "Next question" }).click();
    await expect(question.getByRole("heading", { name: "Question 2 of 5" })).toBeVisible();
    await expect(question.getByRole("heading", { name: "Question 2 of 5" })).toBeFocused();
    const secondQuestion = await question.locator("p").first().innerText();

    // A typed answer and a reload: the same open question, the text kept, nothing sent.
    await answerBox(page).fill("Half an answer I am still writing");
    await page.waitForTimeout(800); // the autosave debounce
    await page.reload();
    await expect(question.getByRole("heading", { name: "Question 2 of 5" })).toBeVisible();
    await expect(question.locator("p").first()).toHaveText(secondQuestion);
    await expect(answerBox(page)).toHaveValue("Half an answer I am still writing");
    const state = (await ok(
      await page.request.get(`${API}/jobs/${jobId}/interview`),
      "GET interview",
    )) as { answered: number; number: number };
    expect([state.number, state.answered]).toEqual([2, 1]);

    // End → summary.
    await question.getByRole("button", { name: "End interview now" }).click();
    const dialog = page.getByRole("dialog", { name: "End the interview now?" });
    await dialog.getByRole("button", { name: "End interview" }).click();
    const summary = page.getByTestId("interview-summary");
    await expect(summary).toBeVisible({ timeout: 20_000 });
    await expect(interview(page)).toHaveAttribute("data-screen", "summary");
    await expect(summary.getByTestId("summary-score")).toBeVisible();
    await expect(summary).toContainText("What went well");
    await expect(summary).toContainText("Before the real interview");

    // Rate.
    await summary.getByRole("button", { name: "Useful", exact: true }).click();
    await expect(summary.getByTestId("rating-status")).toContainText(
      "Saved: you rated this feedback “useful”.",
    );
    await expect(summary.getByRole("button", { name: "Useful", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await wholePage(page, "interview-summary.png");

    // The finished interview is listed, with its transcript.
    const past = page
      .getByRole("region", { name: "Earlier practice interviews for this job" })
      .getByTestId("past-session");
    await expect(past).toHaveCount(1);
    await expect(past).toContainText("1 answer");
    await past.getByRole("button", { name: /^Show the transcript of the interview from / }).click();
    await expect(past).toContainText(ANSWER.slice(0, 40));
    problems.assertNone();
  });

  test("keyboard only on a 390 px screen: a new interview, an answer sent with Ctrl+Enter", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openInterview(page);
    await expect(interview(page)).toHaveAttribute("data-screen", "summary");

    const start = page.getByRole("button", { name: "Start a new practice interview" });
    await start.focus();
    await page.keyboard.press("Enter");
    const question = page.getByTestId("interview-question");
    await expect(question.getByRole("heading", { name: "Question 1 of 5" })).toBeVisible({
      timeout: 20_000,
    });
    await expectNoSidewaysScroll(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/interview-mobile-question.png` });

    await answerBox(page).focus();
    await page.keyboard.type(ANSWER);
    await page.keyboard.press("Control+Enter");
    const feedback = page.getByTestId("interview-feedback");
    await expect(feedback).toBeVisible({ timeout: 20_000 });
    await expect(
      feedback.getByRole("heading", { name: "Feedback on question 1 of 5" }),
    ).toBeFocused();
    await expectNoSidewaysScroll(page);
    await wholePage(page, "interview-mobile.png");

    // Next question from the keyboard.
    const next = feedback.getByRole("button", { name: "Next question" });
    await next.focus();
    await page.keyboard.press("Enter");
    await expect(question.getByRole("heading", { name: "Question 2 of 5" })).toBeFocused();
    problems.assertNone();
  });
});
