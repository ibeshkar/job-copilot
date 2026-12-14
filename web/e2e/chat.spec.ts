// The copilot chat in a real browser, against the real API in offline mode (the deterministic
// stand-in model of app/offline/chat.py, fixture pages and fixture search results; nothing
// leaves the machine). Saves screenshots in test-results/screenshots/chat-*.png.
//
// The journey: a new chat answers from the user's documents (retrieval tool shown) → a board
// change waits on an approval card → declined: the board is unchanged → asked again and
// approved: the card moved → a link the user pasted is read without a second prompt → a link
// the user pasted that is not a demo page is refused as such → a link the copilot proposes
// itself (from a job search) needs the approval card with the exact address → a reload keeps
// the chat, its turns and the open card → an off-topic message gets the fixed answer → (with a
// tight chat budget) a stopped answer is continued → keyboard-only use on a 390 px screen →
// the chat is deleted.
//
// Stand-in specifics the steps rely on (app/offline/chat.py): "move the <company> job to
// applied" reads the board, then asks to update it; "search for … jobs" lists fixture ads with
// their links, and "open the first one" asks to open the first of those links; the only pages
// offline mode can read are the three demo postings of data/fixtures/offline/web.json.
//
// The budget step needs the API started with WORKFLOW_BUDGETS='{"chat":{"max_model_calls":4}}'
// and E2E_CHAT_BUDGET_CALLS=4 in the test's environment; otherwise it is skipped. Four model
// calls are enough for every other turn of this journey (topic check, tool calls, reading a
// posting, answer); the salary question needs more (it reads the board, then estimates).

import { expect, test, type APIResponse, type Locator, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, ensureSignedIn, expectFillsWindow, watchPage } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
const API = "/api/v1";

// The demo posting the chat's board card is made from (offline fixture page).
const CARD_URL = "https://karriere.hafenlicht-energie.example/stellen/data-engineer";
const CARD_COMPANY = "Hafenlicht Energie";
// A demo posting the user pastes: offline mode can read it.
const DEMO_POSTING_URL = "https://careers.kranich-health.example/jobs/ai-engineer-python";
// A link the user pastes that is not a demo page: offline mode refuses to download it.
const UNKNOWN_URL = "https://jobs.example.org/listing/42";

const BUDGET_CALLS = Number(process.env.E2E_CHAT_BUDGET_CALLS ?? 0);

const TERMINAL = new Set(["succeeded", "failed", "interrupted", "cancelled"]);

interface Run {
  id: string;
  status: string;
  error_code: string | null;
  error_message: string | null;
}

interface JobCard {
  id: number;
  title: string;
  company: string;
  status: string;
  url: string | null;
}

interface PendingAction {
  kind: string;
  url: string;
  summary: string;
}

interface ApprovalState {
  pending: { approval_id: string; actions: PendingAction[] } | null;
}

test.describe.configure({ mode: "serial" });

// Shared by the steps (they run in file order on one account).
let jobId = 0;
let threadPath = "";

async function ok(response: APIResponse, what: string): Promise<unknown> {
  expect(response.ok(), `${what}: ${response.status()} ${await response.text()}`).toBe(true);
  return response.status() === 204 ? null : response.json();
}

async function finishRun(page: Page, run: Run): Promise<Run> {
  let current = run;
  for (let attempt = 0; attempt < 120 && !TERMINAL.has(current.status); attempt += 1) {
    await page.waitForTimeout(250);
    current = (await ok(await page.request.get(`${API}/runs/${current.id}`), "GET run")) as Run;
  }
  expect(current.status, `run ${current.id}: ${current.error_message ?? ""}`).toBe("succeeded");
  return current;
}

/**
 * Sets up what the chat needs, with the page's own session: a profile, the demo documents
 * (for retrieval) and one analysed board card. Reuses what an earlier run left.
 */
async function setUpAccount(page: Page): Promise<number> {
  const documents = (await ok(await page.request.get(`${API}/documents`), "GET documents")) as {
    length?: number;
  };
  if (!Array.isArray(documents) || documents.length === 0) {
    const demo = (await ok(await page.request.get(`${API}/profile/demo`), "GET demo profile")) as {
      profile: unknown;
    };
    await ok(
      await page.request.put(`${API}/profile`, { headers: CSRF, data: demo.profile }),
      "PUT profile",
    );
    const run = (await ok(
      await page.request.post(`${API}/documents/demo`, { headers: CSRF }),
      "POST demo documents",
    )) as Run;
    await finishRun(page, run);
  }

  const cards = (await ok(await page.request.get(`${API}/jobs`), "GET jobs")) as JobCard[];
  const existing = cards.find((card) => card.company.includes(CARD_COMPANY));
  if (existing) return existing.id;
  const created = (await ok(
    await page.request.post(`${API}/jobs`, { headers: CSRF, data: { url: CARD_URL } }),
    "POST job",
  )) as JobCard;
  const run = (await ok(
    await page.request.post(`${API}/jobs/${created.id}/workflow/start`, { headers: CSRF }),
    "start fit analysis",
  )) as Run;
  await finishRun(page, run);
  return created.id;
}

async function jobStatus(page: Page, id: number): Promise<string> {
  return ((await ok(await page.request.get(`${API}/jobs/${id}`), "GET job")) as JobCard).status;
}

/** Moves the card back to "saved" (a rerun on the same stack starts from the same place). */
async function resetCard(page: Page, id: number): Promise<void> {
  if ((await jobStatus(page, id)) === "saved") return;
  await ok(
    await page.request.post(`${API}/jobs/${id}/move`, {
      headers: CSRF,
      data: { status: "saved" },
    }),
    "move card back to saved",
  );
}

async function approvalState(page: Page, threadId: string): Promise<ApprovalState> {
  return (await ok(
    await page.request.get(`${API}/chat/threads/${threadId}/approval`),
    "GET approval",
  )) as ApprovalState;
}

function composer(page: Page): Locator {
  return page.getByRole("textbox", { name: "Message to the copilot" });
}

function answers(page: Page): Locator {
  return page.getByRole("log", { name: "Conversation" }).getByTestId("turn-assistant");
}

function userTurns(page: Page, text: string): Locator {
  return page.getByTestId("turn-user").filter({ hasText: text });
}

/** Types a message and sends it with Enter; waits until the turn has finished. */
async function send(page: Page, text: string): Promise<void> {
  const box = composer(page);
  await expect(box).toBeEnabled();
  await box.fill(text);
  await box.press("Enter");
  await expect(userTurns(page, text)).toHaveCount(1);
  await expect(page.getByTestId("composer-note")).not.toHaveAttribute("data-blocked", "true", {
    timeout: 20_000,
  });
}

/** Sends a message that ends with an approval card, and waits for the card. */
async function sendForApproval(page: Page, text: string, kind: string): Promise<Locator> {
  const box = composer(page);
  await expect(box).toBeEnabled();
  await box.fill(text);
  await box.press("Enter");
  const card = page.getByTestId("approval-card");
  await expect(card).toBeVisible({ timeout: 20_000 });
  await expect(card).toHaveAttribute("data-kind", kind);
  return card;
}

function threadIdOf(page: Page): string {
  const id = new URL(page.url()).searchParams.get("thread");
  expect(id, "the open chat is named in the address").toBeTruthy();
  return id ?? "";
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

test.describe("copilot chat", () => {
  test("a new chat answers from the user's documents and shows the retrieval tool", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    jobId = await setUpAccount(page);
    await resetCard(page, jobId);
    const problems = watchPage(page, baseURL ?? "");

    await page.goto("/chat");
    await expect(page.getByRole("heading", { level: 1, name: "Copilot Chat" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Ask the copilot" })).toBeVisible();
    // The profile and documents are there: no "set up first" note.
    await expect(page.getByTestId("chat-setup-notice")).toHaveCount(0);

    // An example fills the box; it does not send.
    const example = page.getByRole("button", { name: /^Use the example: / }).first();
    const exampleText = ((await example.getAttribute("aria-label")) ?? "").replace(
      "Use the example: ",
      "",
    );
    await example.click();
    await expect(composer(page)).toHaveValue(exampleText);
    await expect(composer(page)).toBeFocused();
    await expect(page.getByTestId("turn-user")).toHaveCount(0);

    // The tool switches are the server's (GET /settings/tools).
    await page.getByTestId("tool-toggles").locator("summary").click();
    await expect(page.getByRole("switch", { name: /Search my experience/ })).toBeChecked();

    // Unsent text survives a reload.
    await composer(page).fill("Draft that is not sent yet");
    await page.waitForTimeout(800); // the autosave debounce
    await page.reload();
    await expect(composer(page)).toHaveValue("Draft that is not sent yet");

    const question = "What do my documents say about my experience with RAG?";
    await send(page, question);
    const threadId = threadIdOf(page);
    threadPath = `/chat?thread=${threadId}`;

    const answer = answers(page).last();
    await expect(answer).toContainText('Here is what your documents show about "RAG"');
    // Focus is back in the box after the turn (before anything else is clicked).
    await expect(composer(page)).toBeFocused();
    await expect(answer).toContainText("alex_novak_cv.md");
    const tool = answer.getByTestId("tool-use");
    await expect(tool).toHaveAttribute("data-tool", "search_my_experience");
    await expect(tool).toHaveAttribute("data-outcome", "done");
    await expect(tool).toContainText("Search my experience");
    // One quiet line names the tools; it opens to the details.
    const toolLine = answer.getByTestId("tool-uses").locator("summary");
    await expect(toolLine).toHaveText(/^Used: your documents/);
    await toolLine.click();
    await expect(tool).toContainText("Result (text from the tool, shown as is)");
    // Tool results are text, and this answer wrote no Markdown link: nothing is a link.
    await expect(page.getByRole("log", { name: "Conversation" }).locator("a")).toHaveCount(0);
    // The new chat is in the list, under Recent chats; "New chat" is the header's action.
    await expect(page.getByRole("navigation", { name: "Chats" })).toContainText(question);
    await expect(page.getByRole("heading", { level: 2, name: "Recent chats" })).toBeVisible();
    await expect(page.getByRole("link", { name: "New chat" })).toHaveAttribute("href", "/chat");
    await expect(composer(page)).toHaveAttribute("placeholder", "Ask a follow-up…");
    // "Add documents" opens the Documents group of Memory (since P6).
    await expect(page.getByRole("link", { name: "Add documents" })).toHaveAttribute(
      "href",
      "/memory#documents",
    );

    // Rate the answer: the thumb is pressed, and stays pressed after a reload (the server
    // stored it with the answer's id).
    const good = answer.getByRole("button", { name: "Good answer" });
    await expect(good).toHaveAttribute("aria-pressed", "false");
    await good.click();
    await expect(good).toHaveAttribute("aria-pressed", "true");
    const stored = await page.request.get(`${API}/chat/threads/${threadId}`);
    const rated = ((await stored.json()) as { messages: { feedback: { rating: string } | null }[] })
      .messages;
    expect(rated.at(-1)?.feedback?.rating).toBe("up");
    await page.reload();
    await expect(answers(page).last().getByRole("button", { name: "Good answer" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    // The page fills the window: the conversation and the list scroll on their own.
    await expectFillsWindow(page, "the chat");

    // A follow-up from the template under the newest answer is sent as the next message.
    const followUps = page.getByRole("group", { name: "Follow-up questions" });
    await expect(followUps).toHaveCount(1);
    await followUps.getByRole("button", { name: "Ask: Turn this into two CV bullets." }).click();
    await expect(userTurns(page, "Turn this into two CV bullets.")).toHaveCount(1);
    await expect(page.getByTestId("composer-note")).not.toHaveAttribute("data-blocked", "true", {
      timeout: 20_000,
    });
    await expect(answers(page)).toHaveCount(2);

    await wholePage(page, "chat-tool-use.png");
    problems.assertNone();
  });

  test("a board change waits for approval: declined changes nothing, approved moves the card", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);
    const before = await jobStatus(page, jobId);
    expect(before).toBe("saved");

    const request = `Move the ${CARD_COMPANY} job to applied`;
    let card = await sendForApproval(page, request, "tracker_update");
    await expect(
      card.getByRole("heading", { name: "The copilot wants to change your board" }),
    ).toBeVisible();
    const change = card.getByTestId("approval-change");
    await expect(change).toContainText(CARD_COMPANY);
    await expect(change).toContainText(`(job #${jobId})`);
    await expect(change).toContainText(/from\s*Saved/);
    await expect(change).toContainText(/to\s*Applied/);
    // While the card is open nothing can be sent, and the box says why.
    await expect(composer(page)).toBeDisabled();
    await expect(page.getByTestId("composer-note")).toContainText(
      "Approve or decline the request above first.",
    );
    // The card took the focus when the turn finished.
    await expect(card).toBeFocused();
    await wholePage(page, "chat-approval-tracker.png");

    // Decline: nothing changed on the board.
    await card.getByRole("button", { name: "Decline" }).click();
    await expect(card).toBeHidden({ timeout: 20_000 });
    await expect(answers(page).last()).toContainText(
      "Okay, I haven't changed anything on your board.",
    );
    await expect(
      answers(page).last().locator('[data-tool="update_tracker"]').getByTestId("tool-refusal"),
    ).toContainText("Nothing was done.");
    expect(await jobStatus(page, jobId)).toBe(before);

    // Ask again and approve: the card moved.
    card = await sendForApproval(page, request, "tracker_update");
    await card.getByRole("button", { name: "Approve this change" }).click();
    await expect(card).toBeHidden({ timeout: 20_000 });
    await expect(answers(page).last()).toContainText("Your board is updated.");
    await expect(answers(page).last().locator('[data-tool="update_tracker"]')).toHaveAttribute(
      "data-outcome",
      "done",
    );
    expect(await jobStatus(page, jobId)).toBe("applied");
    await expect(composer(page)).toBeEnabled();
    problems.assertNone();
  });

  test("a link the user pasted is read without a second prompt; a non-demo link is refused", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);
    const threadId = threadIdOf(page);

    // Sent, then reloaded at once (in the middle of the turn, or just after it): the page
    // follows the same run and the message is not sent a second time.
    const pasted = `Please read this posting: ${DEMO_POSTING_URL}`;
    await composer(page).fill(pasted);
    await composer(page).press("Enter");
    await expect(userTurns(page, pasted)).toHaveCount(1);
    await page.reload();
    await expect(answers(page).last()).toContainText("Here is what the posting says:", {
      timeout: 20_000,
    });
    await expect(userTurns(page, pasted)).toHaveCount(1);
    const fetched = answers(page).last().getByTestId("tool-use");
    await expect(fetched).toHaveAttribute("data-tool", "fetch_job_posting");
    await expect(fetched).toHaveAttribute("data-outcome", "done");
    await expect(answers(page).last()).toContainText("Kranich Health GmbH");
    // No approval was needed: the user supplied this exact address.
    await expect(page.getByTestId("approval-card")).toHaveCount(0);
    expect((await approvalState(page, threadId)).pending).toBeNull();

    // A pasted link that is not a demo page: offline mode refuses the download, and the
    // page shows it as a refusal with the reason, not as a crash.
    const unknown = `Please read ${UNKNOWN_URL}`;
    await send(page, unknown);
    const refused = answers(page).last().getByTestId("tool-use");
    await expect(refused).toHaveAttribute("data-outcome", "not_done");
    await expect(refused.getByTestId("tool-refusal")).toContainText(
      "Offline mode can't download web pages",
    );
    await expect(page.getByTestId("approval-card")).toHaveCount(0);
    await expect(page.getByTestId("turn-failure")).toHaveCount(0);
    problems.assertNone();
  });

  test("a link the copilot proposes needs the approval card with the exact address; a reload keeps it", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);
    const threadId = threadIdOf(page);

    await send(page, "Search for AI engineer jobs in Berlin");
    const search = answers(page).last().getByTestId("tool-use");
    await expect(search).toHaveAttribute("data-tool", "search_jobs");
    await expect(answers(page).last()).toContainText("Here are the job ads I found:");

    const card = await sendForApproval(page, "Open the first one", "url_fetch");
    const waiting = (await approvalState(page, threadId)).pending;
    const action = waiting?.actions[0];
    expect(action?.kind).toBe("url_fetch");
    const exactUrl = action?.url ?? "";
    expect(exactUrl).toMatch(/^https:\/\//);

    await expect(
      card.getByRole("heading", { name: "The copilot wants to open this link" }),
    ).toBeVisible();
    // The exact address, character for character, as plain text (no link anywhere).
    await expect(card.getByTestId("approval-url")).toHaveText(exactUrl);
    await expect(card.getByTestId("approval-host")).toHaveText(new URL(exactUrl).host);
    await expect(card.getByTestId("approval-url").locator("strong")).toHaveText(
      new URL(exactUrl).host,
    );
    await expect(card.locator("a")).toHaveCount(0);
    await expect(card).toContainText("you did not type it in your last message");
    await expect(composer(page)).toBeDisabled();
    await wholePage(page, "chat-approval-url.png");

    // A reload: the chat, its turns and the same open card are still there.
    const turnsBefore = await page.getByTestId("turn-user").count();
    await page.reload();
    const reloaded = page.getByTestId("approval-card");
    await expect(reloaded).toBeVisible();
    await expect(reloaded).toHaveAttribute("data-approval-id", waiting?.approval_id ?? "");
    await expect(reloaded.getByTestId("approval-url")).toHaveText(exactUrl);
    await expect(page.getByTestId("turn-user")).toHaveCount(turnsBefore);
    await expect(composer(page)).toBeDisabled();

    // The decision body is the approval id and the decision, nothing else.
    const decision = page.waitForRequest(
      (request) =>
        request.method() === "POST" && request.url().endsWith(`/chat/threads/${threadId}/approval`),
    );
    await reloaded.getByRole("button", { name: "Approve and open this link" }).click();
    expect((await decision).postDataJSON()).toEqual({
      approval_id: waiting?.approval_id,
      decision: "approve",
    });
    await expect(reloaded).toBeHidden({ timeout: 20_000 });
    const opened = answers(page).last().locator('[data-tool="fetch_job_posting"]');
    await expect(opened).toHaveAttribute("data-outcome", "done");
    await expect(answers(page).last()).toContainText("Here is what the posting says:");
    problems.assertNone();
  });

  test("an off-topic message gets the fixed answer and uses no tool", async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);

    await send(page, "Write me a poem about the sea");
    const answer = answers(page).last();
    await expect(answer).toContainText("I can only help with your job search");
    await expect(answer.getByTestId("tool-use")).toHaveCount(0);
    problems.assertNone();
  });

  test("an answer stopped by the chat budget says so and continues from its last step", async ({
    page,
    baseURL,
  }) => {
    test.skip(
      BUDGET_CALLS !== 4,
      'Needs the API started with WORKFLOW_BUDGETS=\'{"chat":{"max_model_calls":4}}\' and E2E_CHAT_BUDGET_CALLS=4.',
    );
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);
    const threadId = threadIdOf(page);

    // Two tools in a row (read the board, then estimate the salary, which asks the model
    // itself) need more than four model calls: the budget stops the run at the fifth.
    const question = `What salary should I ask for the ${CARD_COMPANY} job?`;
    await composer(page).fill(question);
    await composer(page).press("Enter");
    const failure = page.getByTestId("turn-failure");
    await expect(failure).toBeVisible({ timeout: 20_000 });
    const progress = page.getByRole("region", { name: "Answering your message" });
    await expect(progress).toHaveAttribute("data-run-status", "failed");
    await expect(progress).toContainText(`reached its limit of ${BUDGET_CALLS} AI requests`);
    await expect(failure).toContainText("Your message and every finished step are saved.");
    const thread = (await ok(
      await page.request.get(`${API}/chat/threads/${threadId}`),
      "GET thread",
    )) as { can_retry: boolean };
    expect(thread.can_retry).toBe(true);
    await expect(composer(page)).toBeEnabled(); // a new message is still possible
    await wholePage(page, "chat-budget-stopped.png");

    await failure.getByRole("button", { name: "Continue the answer" }).click();
    await expect(page.getByTestId("turn-failure")).toHaveCount(0, { timeout: 20_000 });
    const answer = answers(page).last();
    await expect(answer.locator('[data-tool="estimate_salary"]')).toHaveCount(1);
    await expect(answer).not.toHaveText(/^\s*$/);
    await expect(userTurns(page, question)).toHaveCount(1); // not sent again
    problems.assertNone();
  });

  test("keyboard only on a 390 px screen: open the chat, send, decide an approval", async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await resetCard(page, jobId);
    await page.goto("/chat");
    // The empty chat with its example prompts (they wrap rather than run off the edge).
    await expect(page.getByRole("button", { name: /^Use the example: / })).toHaveCount(3);
    await expectNoSidewaysScroll(page);
    await wholePage(page, "chat-mobile-empty.png");

    // The list of chats is a drawer on a narrow screen, opened from the keyboard.
    const chats = page.getByRole("button", { name: "Recent chats", exact: true });
    await chats.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog", { name: "Recent chats" });
    await expect(drawer).toBeVisible();
    const link = drawer.locator(`a[href="${threadPath}"]`);
    await link.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`\\${threadPath.slice("/chat".length)}$`));
    await expect(drawer).toBeHidden();
    await expect(answers(page).first()).toBeVisible();

    // Send with Enter from the box (reached with the keyboard), then decide with the keyboard.
    await composer(page).focus();
    await page.keyboard.type(`Move the ${CARD_COMPANY} job to applied`);
    await page.keyboard.press("Enter");
    const card = page.getByTestId("approval-card");
    await expect(card).toBeVisible({ timeout: 20_000 });
    await expect(card).toBeFocused();
    await expectNoSidewaysScroll(page);
    await wholePage(page, "chat-mobile-approval.png");

    const decline = card.getByRole("button", { name: "Decline" });
    for (let step = 0; step < 6; step += 1) {
      await page.keyboard.press("Tab");
      if (await decline.evaluate((element) => element === document.activeElement)) break;
    }
    await expect(decline).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(card).toBeHidden({ timeout: 20_000 });
    await expect(answers(page).last()).toContainText(
      "Okay, I haven't changed anything on your board.",
    );
    expect(await jobStatus(page, jobId)).toBe("saved");
    await expect(composer(page)).toBeFocused(); // focus returns to the box after the turn
    await expectNoSidewaysScroll(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/chat-mobile.png` });

    // Dark scheme reads the same.
    await page.getByRole("button", { name: "Switch to dark theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await page.screenshot({ path: `${SCREENSHOT_DIR}/chat-mobile-dark.png` });
    await page.getByRole("button", { name: "Switch to light theme" }).click();
    problems.assertNone();
  });

  test("the chat is deleted after confirmation", async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await page.goto(threadPath);
    const threadId = threadIdOf(page);
    const list = page.getByRole("navigation", { name: "Chats" });

    await list
      .getByRole("listitem")
      .filter({ has: page.locator(`a[href="${threadPath}"]`) })
      .getByRole("button", {
        name: "Delete chat “What do my documents say about my experience with RAG?”",
      })
      .click();
    const dialog = page.getByRole("dialog", { name: "Delete this chat?" });
    await expect(dialog).toContainText("Changes the copilot already made to your board stay.");
    await dialog.getByRole("button", { name: "Delete chat" }).click();
    await expect(dialog).toBeHidden();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(list.locator(`a[href="${threadPath}"]`)).toHaveCount(0);
    const gone = await page.request.get(`${API}/chat/threads/${threadId}`);
    expect(gone.status()).toBe(404);
    problems.assertNone();
  });
});
