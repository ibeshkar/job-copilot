// The first-run journey, the board, "What I know about you", settings and help in a real
// browser, against the real API in offline mode (built-in AI stand-ins; nothing leaves the
// server and nothing costs money).
//
// The journey (brief WEB_CORE, "Browser acceptance"): register -> guided to /welcome -> fill
// the profile -> upload a synthetic CV -> preferences -> add a first job by pasting its text ->
// lands on /board/<id> -> on /board the card is in Saved -> move it to Applied with the
// keyboard -> Undo -> the history shows both events -> edit notes -> reload: everything
// persists -> /memory shows profile and preferences; add a style rule, delete it -> /settings
// shows offline mode and the unconfigured integrations -> /help renders and answers.
// Plus: the sample-data shortcut for a second new user, and a narrow-screen pass.
//
// Each test registers its own new account, so the journey always starts from an empty board
// and does not depend on the shared e2e account of the other specs.
//
// Files: the CV and the posting are the synthetic samples in data/samples/ of the repository.
// Run from web/ (or a copy of it): set E2E_REPO_ROOT when the copy is not inside the repository.

import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Locator, type Page } from "@playwright/test";

import { E2E_PASSWORD, SCREENSHOT_DIR, authStatus, expectFillsWindow, watchPage } from "./helpers";

const REPO_ROOT = process.env.E2E_REPO_ROOT ?? path.resolve(process.cwd(), "..");
const CV_PATH = path.join(REPO_ROOT, "data/samples/persona/alex_novak_cv.md");
const POSTING_PATH = path.join(REPO_ROOT, "data/samples/jobs/01_good_fit_junior_ai_engineer.md");

const RUN = Date.now().toString(36);
const USER = {
  name: "Robin Example",
  email: `core-${RUN}@example.com`,
  password: E2E_PASSWORD,
};
const JOB = { title: "Junior AI Engineer", company: "Lumen Health" };
const RULE = "Never use the word synergy in a letter";
const NOTES = "Contact: Ms Weber. Ask about the on-call rota.";

/** Registers a new account through the sign-up form; lands on Overview, ends on /board. */
async function registerNewUser(page: Page, user: { name: string; email: string }) {
  await page.goto("/register");
  await page.getByRole("textbox", { name: "Your name" }).fill(user.name);
  await page.getByRole("textbox", { name: "Email" }).fill(user.email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(USER.password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/overview$/);
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  // A new account sees the three first steps instead of empty panels.
  await expect(page.getByTestId("overview-first-steps")).toContainText(
    "Get started in three steps",
  );
  await page.goto("/board");
  await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
}

async function signInAs(page: Page, email: string) {
  await page.goto("/login");
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(USER.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/overview$/);
  await page.goto("/board");
}

function stepHeading(page: Page, label: string): Locator {
  return page.getByRole("heading", { level: 2, name: new RegExp(`^Step \\d of 4: ${label}$`) });
}

function card(scope: Page | Locator, title: string): Locator {
  return scope.getByTestId("job-card").filter({ hasText: title });
}

/** A full-page screenshot from the top, without focus or hover left over from the test. */
async function screenshot(page: Page, name: string): Promise<void> {
  await page.mouse.move(0, 0);
  await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur();
    window.scrollTo(0, 0);
  });
  await page.screenshot({ path: `${SCREENSHOT_DIR}/${name}`, fullPage: true });
}

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
}

/** Presses ArrowDown in an open menu until the item with `name` has focus, then Enter. */
async function chooseMenuItemByKeyboard(page: Page, name: string): Promise<void> {
  for (let presses = 0; presses < 6; presses += 1) {
    await page.keyboard.press("ArrowDown");
    const focused = await page.evaluate(() => document.activeElement?.textContent?.trim() ?? "");
    if (focused === name) {
      await page.keyboard.press("Enter");
      return;
    }
  }
  throw new Error(`menu item "${name}" was never focused`);
}

/** Opens a card's details beside the board, through its "…" menu. */
async function openDetails(page: Page, title: string): Promise<void> {
  await page.getByRole("button", { name: `Move or open ${title}` }).click();
  await page.getByRole("menuitem", { name: "Details and history" }).click();
}

interface HistoryEvent {
  from_status: string | null;
  to_status: string;
  source: string;
  undone: boolean;
}

async function jobHistory(page: Page, jobId: number): Promise<HistoryEvent[]> {
  const response = await page.request.get(`/api/v1/jobs/${jobId}/history`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as HistoryEvent[];
}

test.describe.configure({ mode: "serial" });

test.describe("first run, board, memory, settings and help (offline)", () => {
  test.beforeEach(async ({ page }) => {
    const status = await authStatus(page);
    test.skip(!status.offline_mode, "needs the API in offline mode (JOBCOPILOT_OFFLINE=true)");
    test.skip(!status.registration_open, "needs open registration (ALLOW_REGISTRATION=true)");
  });

  test.describe("desktop (1280x800)", () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test("register, set up, add a job, move it, undo, notes, memory, settings, help", async ({
      page,
      baseURL,
    }) => {
      test.setTimeout(120_000);
      const problems = watchPage(page, baseURL!);
      const cvText = readFileSync(CV_PATH, "utf8");
      const postingText = readFileSync(POSTING_PATH, "utf8");

      // ---- A new user is guided from the board to the first-run steps -------------------
      await registerNewUser(page, USER);
      // The offline demo's key check always passes: no AI key banner.
      await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
      await expect(page.getByTestId("ai-key-banner")).toHaveCount(0);
      // The chat works before setup but says it doesn't know the user yet.
      await page.goto("/chat");
      const chatNotice = page.getByTestId("chat-setup-notice");
      await expect(chatNotice).toContainText("I don't know your profile or experience yet");
      await expect(chatNotice.getByRole("link", { name: "Get started" })).toHaveAttribute(
        "href",
        "/welcome?step=profile",
      );
      await expect(page.getByRole("textbox", { name: "Message to the copilot" })).toBeEnabled();
      await page.goto("/board");
      const callout = page.getByTestId("setup-callout");
      await expect(callout).toBeVisible();
      await expect(callout).toContainText("Your profile: to do");
      await expect(page.getByTestId("empty-state")).toContainText("No applications yet");
      await callout.getByRole("link", { name: "Get started" }).click();
      await expect(page).toHaveURL(/\/welcome/);
      await expect(page).toHaveTitle("Get started · Job-Copilot");
      await expect(page.getByRole("heading", { level: 1, name: "Get started" })).toBeVisible();
      await expect(stepHeading(page, "Your profile")).toBeVisible();
      const steps = page.getByRole("navigation", { name: "Setup steps" });
      await expect(steps.getByRole("link")).toHaveCount(4);
      await expect(
        page.getByRole("button", { name: "Use the sample profile and documents" }),
      ).toBeVisible();
      await screenshot(page, "core-welcome.png");

      // ---- Step 1: profile ---------------------------------------------------------------
      const profile = page.getByRole("form", { name: "Profile" });
      await profile.getByRole("textbox", { name: "Your name" }).fill(USER.name);
      await profile.getByRole("textbox", { name: "Email" }).fill(USER.email);
      await profile
        .getByRole("textbox", { name: /^Target roles/ })
        .fill("AI Engineer, ML Engineer");
      await profile.getByRole("textbox", { name: /^Locations/ }).fill("Berlin");
      await profile.getByRole("button", { name: "Save and continue" }).click();

      // ---- Step 2: upload a synthetic CV (indexed by the offline embeddings) -------------
      await expect(stepHeading(page, "Your CV and documents")).toBeVisible();
      await expect(page.getByTestId("step-profile")).toHaveAttribute("data-done", "true");
      await page
        .locator('input[type="file"][aria-label="Add your CV and documents"]')
        .setInputFiles({
          name: "alex_novak_cv.md",
          mimeType: "text/markdown",
          buffer: Buffer.from(cvText, "utf8"),
        });
      const result = page.getByTestId("upload-result");
      await expect(result).toContainText("added 1 document", { timeout: 60_000 });
      await expect(result).toContainText("alex_novak_cv.md");
      await expect(page.getByRole("list", { name: "Stored documents" })).toContainText(
        "alex_novak_cv.md",
      );
      await expect(page.getByTestId("step-documents")).toHaveAttribute("data-done", "true");
      await page.getByTestId("documents-continue").click();

      // ---- Step 3: preferences -----------------------------------------------------------
      await expect(stepHeading(page, "Writing preferences")).toBeVisible();
      const preferences = page.getByRole("form", { name: "Writing preferences" });
      await preferences.getByRole("radio", { name: /^Concise/ }).check();
      await preferences.getByRole("radio", { name: /^Short/ }).check();
      await preferences.getByRole("button", { name: "Save and continue" }).click();

      // ---- Step 4: the first job, pasted as text: lands in its workspace -----------------
      await expect(stepHeading(page, "Your first job")).toBeVisible();
      await expect(page.getByTestId("step-preferences")).toHaveAttribute("data-done", "true");
      const addJob = page.getByRole("form", { name: "Add a job" });
      await addJob.getByRole("textbox", { name: /^Job posting text/ }).fill(postingText);
      await addJob.getByRole("textbox", { name: /^Role/ }).fill(JOB.title);
      await addJob.getByRole("textbox", { name: /^Employer/ }).fill(JOB.company);
      await addJob.getByRole("button", { name: "Add job and open it" }).click();
      await expect(page).toHaveURL(/\/board\/\d+$/);
      const jobId = Number(/\/board\/(\d+)$/.exec(page.url())![1]);

      // ---- The board: the card is in Saved; setup is complete ----------------------------
      await page.goto("/board");
      await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
      await expect(page.getByTestId("setup-callout")).toHaveCount(0);
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toBeVisible();
      await expect(page.getByTestId("board-count")).toHaveText("1 job");

      // ---- Move it to Applied with the keyboard only -------------------------------------
      const moveButton = page.getByRole("button", { name: `Move or open ${JOB.title}` });
      await moveButton.focus();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("menu")).toBeVisible();
      await chooseMenuItemByKeyboard(page, "Applied");
      await expect(card(page.getByTestId("column-applied"), JOB.title)).toBeVisible();
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toHaveCount(0);
      const notice = page.getByTestId("move-notice");
      await expect(notice).toContainText("Applied");

      // ---- Undo, also with the keyboard ---------------------------------------------------
      const undo = notice.getByRole("button", { name: `Undo moving ${JOB.title} to Applied` });
      await undo.focus();
      await page.keyboard.press("Enter");
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toBeVisible();
      await expect(card(page.getByTestId("column-applied"), JOB.title)).toHaveCount(0);

      // The server kept the move and records the undo on it (the API marks it undone rather
      // than writing a second event); the card is back in Saved.
      const history = await jobHistory(page, jobId);
      const move = history.find((e) => e.source === "manual" && e.to_status === "applied");
      expect(move, "the manual move to Applied is in the history").toBeTruthy();
      expect(move!.undone).toBe(true);

      // ---- The details drawer: history and notes -----------------------------------------
      await openDetails(page, JOB.title);
      const drawer = page.getByTestId("job-drawer");
      await expect(drawer).toBeVisible();
      const events = drawer.getByTestId("history-event");
      // Both the move and its undo are visible: the move to Applied, marked "(undone)".
      const undoneMove = events.filter({ hasText: "Applied" }).first();
      await expect(undoneMove).toContainText("(undone)");
      await expect(undoneMove).toContainText("By: ");
      await expect(drawer.getByRole("link", { name: "Open job" })).toHaveAttribute(
        "href",
        `/board/${jobId}`,
      );
      await drawer.getByRole("textbox", { name: /^Next step/ }).fill("Send the application");
      await drawer.getByRole("textbox", { name: /^Notes/ }).fill(NOTES);
      await drawer.getByRole("button", { name: "Save notes" }).click();
      await expect(drawer.getByTestId("notes-status")).toHaveText("Saved.");
      await page.keyboard.press("Escape");
      await expect(drawer).toBeHidden();
      await expect(card(page, JOB.title)).toContainText("Send the application");

      // ---- Reload: everything persists ---------------------------------------------------
      await page.reload();
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toBeVisible();
      await expect(card(page, JOB.title)).toContainText("Send the application");
      // A click on the card's body opens its details too.
      await card(page, JOB.title)
        .getByText(/^Saved /)
        .click();
      const reopened = page.getByTestId("job-drawer");
      await expect(reopened.getByRole("textbox", { name: /^Notes/ })).toHaveValue(NOTES);
      await expect(
        reopened.getByTestId("history-event").filter({ hasText: "(undone)" }),
      ).toHaveCount(1);
      await page.keyboard.press("Escape");
      await expect(reopened).toBeHidden();

      // ---- The columns fill the window; hidden columns are announced ---------------------
      // One card fits, so the page does not scroll and every column ends at the same height,
      // 40 px above the window's bottom edge (the page's own padding, then the scroll row's).
      const layout = await page.evaluate(() => {
        const sections = document.querySelectorAll('[data-testid="board-columns"] > section');
        return {
          pageHeight: document.documentElement.scrollHeight,
          windowHeight: window.innerHeight,
          bottoms: Array.from(sections, (s) => Math.round(s.getBoundingClientRect().bottom)),
        };
      });
      expect(layout.pageHeight).toBe(layout.windowHeight);
      expect(new Set(layout.bottoms).size).toBe(1);
      expect(layout.windowHeight - layout.bottoms[0]!).toBe(40);
      await expectFillsWindow(page, "Applications board");
      // At 1280 px the Closed column is out of view: a fade and "Scroll columns right".
      const row = page.getByTestId("board-columns");
      const scrollRight = page.getByRole("button", { name: "Scroll columns right" });
      await expect(scrollRight).toHaveAttribute("aria-controls", "board-columns");
      await expect(page.getByRole("button", { name: "Scroll columns left" })).toHaveCount(0);
      await scrollRight.focus();
      await page.keyboard.press("Enter");
      // At the end of the row the right button goes and the left one takes the focus.
      await expect(scrollRight).toHaveCount(0);
      const scrollLeft = page.getByRole("button", { name: "Scroll columns left" });
      await expect(scrollLeft).toBeFocused();
      expect(await row.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
      await page.keyboard.press("Enter");
      await expect(scrollLeft).toHaveCount(0);
      await expect(scrollRight).toBeFocused();
      expect(await row.evaluate((el) => el.scrollLeft)).toBe(0);
      await screenshot(page, "core-board-desktop.png");

      // ---- Memory ("What I know about you") ---------------------------------------------
      await page
        .getByRole("navigation", { name: "Main" })
        .getByRole("link", { name: "Memory" })
        .click();
      await expect(page).toHaveURL(/\/memory$/);
      await expect(page.getByRole("heading", { level: 1, name: "Memory" })).toBeVisible();
      await expect(page.getByTestId("memory-profile")).toContainText(USER.name);
      await expect(page.getByTestId("memory-profile")).toContainText("AI Engineer");
      await expect(page.getByTestId("memory-preferences")).toContainText("Concise");
      await expect(page.getByTestId("memory-documents")).toContainText("alex_novak_cv.md");

      const ruleInput = page.getByRole("textbox", { name: /^New writing rule/ });
      await ruleInput.fill(RULE);
      await page.getByRole("button", { name: "Add rule" }).click();
      await expect(page.getByTestId("rule-status")).toHaveText("Rule added.");
      await expect(page.getByTestId("style-rule").filter({ hasText: RULE })).toBeVisible();
      await screenshot(page, "core-memory.png");
      await page.getByRole("button", { name: `Delete rule: ${RULE}` }).click();
      const confirm = page.getByRole("dialog", { name: "Delete this writing rule?" });
      await confirm.getByRole("button", { name: "Delete rule" }).click();
      await expect(page.getByTestId("rule-status")).toHaveText("Rule deleted.");
      await expect(page.getByTestId("style-rule").filter({ hasText: RULE })).toHaveCount(0);

      // ---- Settings: offline mode and what is not configured -----------------------------
      await page.goto("/settings");
      await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
      await expect(page.getByTestId("settings-account")).toContainText(USER.email);
      await expect(page.getByTestId("status-offline")).toContainText("On: sample data");
      // Offline: AI and search are stand-ins, Gmail is the sample mailbox (the server reports
      // these as usable). The other rows say what this server has set up, read from the API.
      await expect(page.getByTestId("status-ai")).toContainText("Offline stand-in");
      await expect(page.getByTestId("status-web_search")).toContainText("Offline stand-in");
      await expect(page.getByTestId("status-gmail")).toContainText("Sample mailbox");
      const server = (await (await page.request.get("/api/v1/settings/status")).json()) as {
        token_encryption_configured: boolean;
        tracing_enabled: boolean;
      };
      await expect(page.getByTestId("status-token_encryption")).toContainText(
        server.token_encryption_configured ? "Configured" : "Not configured",
      );
      await expect(page.getByTestId("status-tracing")).toContainText(
        server.tracing_enabled ? "On" : "Off",
      );
      await expect(page.getByRole("textbox")).toHaveCount(0);
      await screenshot(page, "core-settings.png");

      // ---- Help: the static guide and the help bot (offline stand-in) ----------------------
      await page.goto("/help");
      await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();
      const question = page.getByRole("textbox", { name: /^Your question about using/ });
      await question.fill("How do I add a job to my board?");
      await page.getByRole("button", { name: "Ask", exact: true }).click();
      const exchange = page.getByTestId("help-exchange").first();
      await expect(exchange).toContainText("How do I add a job to my board?", {
        timeout: 30_000,
      });
      await expect(page.getByTestId("help-pending")).toHaveCount(0, { timeout: 30_000 });
      await expect(exchange.locator("script, iframe")).toHaveCount(0);

      problems.assertNone();
    });

    test("a column with more cards than fit scrolls on its own; the page never does", async ({
      page,
      baseURL,
    }) => {
      test.setTimeout(90_000);
      const problems = watchPage(page, baseURL!);
      await registerNewUser(page, { name: "Tall Column", email: `core-tall-${RUN}@example.com` });
      // A set-up account (sample profile and documents), as a returning user has: no setup
      // callout above the board.
      const csrf = { "X-Requested-With": "jobcopilot" };
      const demo = await page.request.get("/api/v1/profile/demo");
      expect(demo.ok(), "GET demo profile").toBe(true);
      const { profile } = (await demo.json()) as { profile: unknown };
      expect(
        (await page.request.put("/api/v1/profile", { headers: csrf, data: profile })).ok(),
      ).toBe(true);
      const started = await page.request.post("/api/v1/documents/demo", { headers: csrf });
      expect(started.ok(), "POST demo documents").toBe(true);
      const { id: runId } = (await started.json()) as { id: string };
      await expect
        .poll(
          async () =>
            ((await (await page.request.get(`/api/v1/runs/${runId}`)).json()) as { status: string })
              .status,
          { timeout: 30_000 },
        )
        .toBe("succeeded");
      const postingText = readFileSync(POSTING_PATH, "utf8");
      // Eight saved roles: far more than one column shows at 1280 × 800 (offline, no model).
      for (let index = 1; index <= 8; index += 1) {
        const created = await page.request.post("/api/v1/jobs", {
          headers: csrf,
          data: {
            text: `${postingText}\n\nReference number: TALL-${index}`,
            title: `Tall column role ${index}`,
            company: "Lumen Health",
          },
        });
        expect(created.ok(), `POST /jobs #${index}`).toBe(true);
      }
      await page.goto("/board");
      await expect(page.getByTestId("setup-callout")).toHaveCount(0);
      const saved = page.getByTestId("column-saved");
      await expect(saved.getByRole("listitem")).toHaveCount(8);
      await expectFillsWindow(page, "Applications board with a tall column");
      // The cards scroll inside their column; the heading and "+ Add" stay in view.
      const body = page.locator("#column-saved-cards");
      const sizes = await body.evaluate((el) => ({
        scroll: el.scrollHeight,
        client: el.clientHeight,
      }));
      expect(sizes.scroll).toBeGreaterThan(sizes.client);
      const add = saved.getByRole("button", { name: "Add an application to Saved" });
      await expect(add).toBeInViewport();
      const lastCard = saved.getByRole("listitem").last();
      await expect(lastCard).not.toBeInViewport();
      await lastCard.scrollIntoViewIfNeeded();
      await expect(lastCard).toBeInViewport();
      await expect(add).toBeInViewport();
      expect(await page.evaluate(() => window.scrollY)).toBe(0);
      // The List scrolls inside its frame too, under a header row that stays in view.
      await page.getByRole("tab", { name: "List" }).click();
      await expect(page.getByTestId("board-table").getByRole("row")).toHaveCount(9);
      await expectFillsWindow(page, "Applications list with eight rows");
      problems.assertNone();
    });

    test("the sample profile and documents set up a second new user in one step", async ({
      page,
      baseURL,
    }) => {
      test.setTimeout(90_000);
      const problems = watchPage(page, baseURL!);
      await registerNewUser(page, { name: "Sam Sample", email: `core-sample-${RUN}@example.com` });
      await page.getByTestId("setup-callout").getByRole("link", { name: "Get started" }).click();
      await expect(page).toHaveURL(/\/welcome/);
      await page.getByRole("button", { name: "Use the sample profile and documents" }).click();
      // Profile and documents are done; the wizard goes on with an optional step.
      await expect(page.getByTestId("step-profile")).toHaveAttribute("data-done", "true", {
        timeout: 60_000,
      });
      await expect(page.getByTestId("step-documents")).toHaveAttribute("data-done", "true", {
        timeout: 60_000,
      });
      await page.goto("/board");
      await expect(page.getByTestId("setup-callout")).toHaveCount(0);
      await page.goto("/memory");
      await expect(page.getByTestId("memory-documents")).not.toContainText("No documents");
      problems.assertNone();
    });
  });

  test.describe("narrow screen (390x844)", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("board, welcome, memory and settings fit a phone; one stage at a time", async ({
      page,
      baseURL,
    }) => {
      const problems = watchPage(page, baseURL!);
      await signInAs(page, USER.email);
      await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
      await expect(page.getByTestId("board-list")).toBeVisible();
      await expect(page.getByTestId("board-columns")).toHaveCount(0);
      const stages = page.getByRole("radiogroup", { name: "Stage" });
      await expect(stages).toBeVisible();
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toBeVisible();
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
      await screenshot(page, "core-board-mobile.png");

      // Touch: the stage picker switches the list; the move menu works with a tap.
      // The chip's radio input is visually hidden: tap its visible label.
      await stages.locator("label", { hasText: /^Applied \(/ }).tap();
      await expect(stages.getByRole("radio", { name: /^Applied/ })).toBeChecked();
      await expect(page.getByTestId("column-applied")).toBeVisible();
      await expect(card(page, JOB.title)).toHaveCount(0);
      // The chip's radio input is visually hidden: tap its visible label.
      await stages.locator("label", { hasText: /^Saved \(/ }).tap();
      await expect(stages.getByRole("radio", { name: /^Saved/ })).toBeChecked();
      await page.getByRole("button", { name: `Move or open ${JOB.title}` }).tap();
      await page.getByRole("menuitem", { name: "Interview" }).tap();
      await expect(page.getByTestId("move-notice")).toContainText("Interview");
      await page
        .getByTestId("move-notice")
        .getByRole("button", { name: `Undo moving ${JOB.title} to Interview` })
        .tap();
      await expect(card(page.getByTestId("column-saved"), JOB.title)).toBeVisible();

      // The List view: only the table scrolls sideways, never the page.
      await page.getByRole("tab", { name: "List" }).tap();
      await expect(page).toHaveURL(/\/board\?view=list$/);
      await expect(page.getByRole("table", { name: /^Applications/ })).toBeVisible();
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
      await page.reload();
      await expect(page.getByRole("tab", { name: "List" })).toHaveAttribute(
        "aria-selected",
        "true",
      );

      for (const route of ["/welcome", "/memory", "/settings", "/help"]) {
        await page.goto(route);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        expect(await horizontalOverflow(page), `${route} overflows at 390px`).toBeLessThanOrEqual(
          0,
        );
      }
      problems.assertNone();
    });
  });
});
