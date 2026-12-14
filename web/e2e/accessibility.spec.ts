// What: the accessibility pass of the redesign (P8): one journey through the main features
//       with the keyboard only (add a job → move its card → apply a CV fix → undo an Inbox
//       update → ask the chat), with a visible focus ring at every stop; every button and link
//       on every page has a name a screen reader can say, at 1280 and 390 px; and with
//       "reduce motion" nothing animates.
// Why: the other specs check single features; this one checks that a keyboard user can get
//      through the product's main path in one go, and that no icon-only control was left
//      without a name anywhere. Contrast is checked by src/theme/tokens.test.ts.
// Setup that isn't part of the journey (uploading a CV file, letting the sample mailbox
// deliver mail) goes through the API, as a test fixture.

import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { authStatus, ensureSignedIn, ownAccount, watchPage } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
const CV_FIXTURE = path.resolve(
  process.env.ATS_FIXTURE_DIR ?? path.join(process.cwd(), "..", "data", "fixtures", "ats"),
  "two_column_header_table.pdf",
);
const JOB = { title: "Keyboard Path Engineer", company: "Tastenfeld Systems GmbH" };

interface Focused {
  name: string;
  ring: boolean;
  tag: string;
}

/** What has keyboard focus, as a user would name it, and whether its focus ring shows. */
async function focused(page: Page): Promise<Focused> {
  return page.evaluate(() => {
    const element = document.activeElement as HTMLElement | null;
    if (!element || element === document.body) return { name: "", ring: false, tag: "" };
    const labelled = element.getAttribute("aria-labelledby");
    const label =
      element.getAttribute("aria-label") ??
      (labelled ? document.getElementById(labelled.split(" ")[0] ?? "")?.textContent : null) ??
      (element as HTMLInputElement).labels?.[0]?.textContent ??
      element.textContent ??
      "";
    // The ring may be drawn by the element or, for inputs inside a wrapper, by the wrapper.
    const ringOf = (node: Element) => {
      const style = window.getComputedStyle(node);
      return (
        (style.outlineStyle !== "none" && Number.parseFloat(style.outlineWidth) > 0) ||
        style.boxShadow !== "none"
      );
    };
    const isField = ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName);
    const ring =
      (element.matches(":focus-visible") && ringOf(element)) ||
      (isField && element.parentElement !== null && ringOf(element.parentElement));
    return { name: label.replace(/\s+/g, " ").trim(), ring, tag: element.tagName };
  });
}

/** Presses Tab until the focused control's name matches; fails when it is never reached, or
 *  when a stop on the way shows no focus ring. */
async function tabTo(page: Page, name: RegExp, { limit = 120, back = false } = {}) {
  const passed: string[] = [];
  for (let step = 0; step < limit; step += 1) {
    await page.keyboard.press(back ? "Shift+Tab" : "Tab");
    const now = await focused(page);
    if (!now.tag) continue; // the document itself (focus wrapped around the page)
    passed.push(now.name);
    expect(now.ring, `focus ring on "${now.name}" (${now.tag})`).toBe(true);
    if (name.test(now.name)) return;
  }
  throw new Error(`Tab never reached ${name}; passed: ${passed.join(" | ")}`);
}

async function waitForRun(page: Page, runId: string): Promise<void> {
  await expect
    .poll(
      async () => {
        const run = (await (await page.request.get(`/api/v1/runs/${runId}`)).json()) as {
          status: string;
        };
        return run.status;
      },
      { timeout: 30_000, message: `run ${runId}` },
    )
    .toBe("succeeded");
}

async function post(page: Page, url: string, data?: object): Promise<{ id?: string }> {
  const response = await page.request.post(url, { headers: CSRF, data: data ?? {} });
  expect(response.ok(), `POST ${url}: ${await response.text()}`).toBe(true);
  return (await response.json()) as { id?: string };
}

/** The sample mailbox, imported, then one sync that delivers the interview invitation (it
 *  moves a card and offers Undo in the Inbox). */
async function inboxWithAMove(page: Page): Promise<void> {
  await post(page, "/api/v1/gmail/fixture/connect", { consent_acknowledged: true });
  await waitForRun(page, (await post(page, "/api/v1/gmail/preview", {})).id!);
  await waitForRun(page, (await post(page, "/api/v1/gmail/import", { create_cards: true })).id!);
  await post(page, "/api/v1/gmail/fixture/advance");
  await waitForRun(page, (await post(page, "/api/v1/gmail/sync")).id!);
}

test.describe.configure({ mode: "serial" });

test.describe("accessibility", () => {
  test.beforeEach(async ({ page }) => {
    await ensureSignedIn(page, ownAccount("a11y"));
    test.skip(!(await authStatus(page)).offline_mode, "Needs the API in offline mode.");
  });

  test("keyboard only: add a job, move it, apply a CV fix, undo an Inbox update, ask the chat", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(240_000);
    await page.setViewportSize({ width: 1280, height: 800 });
    const problems = watchPage(page, baseURL!);
    await inboxWithAMove(page);

    // ---- Add a job ----------------------------------------------------------------------
    await page.goto("/board");
    await tabTo(page, /^Add application$/);
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Add application" });
    await expect(dialog).toBeVisible();
    await tabTo(page, /^Paste the posting text$/);
    await page.keyboard.press("ArrowRight"); // the mode switch is a radio group
    await tabTo(page, /^Link to the job posting/);
    await page.keyboard.type("https://jobs.tastenfeld.example/keyboard-path");
    await tabTo(page, /^Role/);
    await page.keyboard.type(JOB.title);
    await tabTo(page, /^Employer/);
    await page.keyboard.type(JOB.company);
    await page.keyboard.press("Enter"); // submits the form
    await expect(page).toHaveURL(/\/board\/\d+$/);
    await expect(
      page.getByRole("heading", { level: 1, name: new RegExp(JOB.title) }),
    ).toBeVisible();

    // ---- Move its card to Applied (and back with Undo) ------------------------------------
    await page.goto("/board");
    await tabTo(page, new RegExp(`^Move or open ${JOB.title}$`));
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menu")).toBeVisible();
    for (let step = 0; step < 12; step += 1) {
      await page.keyboard.press("ArrowDown");
      const item = await focused(page);
      if (/^Applied/.test(item.name)) break;
    }
    await page.keyboard.press("Enter");
    const notice = page.getByTestId("move-notice");
    await expect(notice).toContainText("Applied");
    await expect(
      page.getByTestId("column-applied").getByText(JOB.title, { exact: true }),
    ).toBeVisible();

    // ---- Apply a CV fix --------------------------------------------------------------------
    await page.goto("/cv");
    await page.locator('input[type="file"]').first().setInputFiles(CV_FIXTURE);
    await page.waitForURL(/\/cv\/\d+/, { timeout: 30_000 });
    await expect(page.getByRole("heading", { level: 1, name: "CV Studio" })).toBeVisible();
    await tabTo(page, /^Apply fix: /);
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("cv-issue-outcome").first()).toBeVisible({ timeout: 30_000 });

    // ---- Undo an Inbox update -------------------------------------------------------------
    await page.goto("/gmail");
    await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
    // On a wide screen the newest update is open next to the list; its card has the Undo.
    await tabTo(page, /^Undo change: /);
    await page.keyboard.press("Enter");
    const confirm = page.getByRole("dialog", { name: "Undo this change?" });
    await expect(confirm).toBeVisible();
    await tabTo(page, /^Undo change$/);
    await page.keyboard.press("Enter");
    await expect(confirm).toBeHidden();
    await expect(page.getByTestId("inbox-undone")).toBeVisible();

    // ---- Ask the chat ---------------------------------------------------------------------
    await page.goto("/chat");
    await tabTo(page, /^Message to the copilot/);
    await page.keyboard.type("Which applications are in Applied?");
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("turn-assistant").first()).toBeVisible({ timeout: 60_000 });

    problems.assertNone();
  });

  const PAGES = [
    "/overview",
    "/board",
    "/board?view=list",
    "/interview",
    "/jobs",
    "/jobs/sources",
    "/cv",
    "/gmail",
    "/gmail?tab=review",
    "/gmail?tab=alerts",
    "/chat",
    "/memory",
    "/help",
    "/settings",
    "/welcome",
  ];

  for (const size of [
    { width: 1280, height: 800 },
    { width: 390, height: 844 },
  ]) {
    test(`every button and link has a name (${size.width} px)`, async ({ page }) => {
      test.setTimeout(120_000);
      await page.setViewportSize(size);
      const jobs = (await (await page.request.get("/api/v1/jobs")).json()) as { id: number }[];
      const pages = jobs[0] ? [...PAGES, `/board/${jobs[0].id}`] : PAGES;
      const unnamed: string[] = [];
      for (const url of pages) {
        await page.goto(url);
        await page.waitForLoadState("networkidle").catch(() => undefined);
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        const found = await page.evaluate(() => {
          const visible = (node: Element) => {
            const box = node.getBoundingClientRect();
            const style = window.getComputedStyle(node);
            return box.width > 0 && box.height > 0 && style.visibility !== "hidden";
          };
          const nameOf = (node: Element): string => {
            const labelledBy = node.getAttribute("aria-labelledby");
            if (labelledBy) {
              return labelledBy
                .split(" ")
                .map((id) => document.getElementById(id)?.textContent ?? "")
                .join(" ")
                .trim();
            }
            const own = node.getAttribute("aria-label") ?? node.getAttribute("title") ?? "";
            if (own.trim()) return own.trim();
            const images = [...node.querySelectorAll("img[alt]")].map((img) =>
              img.getAttribute("alt"),
            );
            const labels = (node as HTMLInputElement).labels?.length
              ? [...((node as HTMLInputElement).labels ?? [])].map((l) => l.textContent)
              : [];
            return [(node as HTMLElement).innerText, ...images, ...labels]
              .filter(Boolean)
              .join(" ")
              .trim();
          };
          return [
            ...document.querySelectorAll(
              "a[href], button, [role=button], [role=tab], [role=menuitem], [role=switch], input:not([type=hidden]), select, textarea",
            ),
          ]
            .filter((node) => visible(node) && node.getAttribute("aria-hidden") !== "true")
            .filter((node) => !nameOf(node))
            .map((node) => node.outerHTML.slice(0, 160));
        });
        unnamed.push(...found.map((html) => `${url}: ${html}`));
      }
      expect(unnamed, "controls without an accessible name").toEqual([]);
    });
  }

  test("with reduced motion nothing animates", async ({ browser, baseURL }) => {
    const context = await browser.newContext({ baseURL, reducedMotion: "reduce" });
    const page = await context.newPage();
    await ensureSignedIn(page, ownAccount("a11y-motion"));
    for (const url of ["/overview", "/board", "/help", "/jobs"]) {
      await page.goto(url);
      await page.waitForLoadState("networkidle").catch(() => undefined);
      const moving = await page.evaluate(() =>
        [...document.querySelectorAll("body *")]
          .map((node) => ({ node, style: window.getComputedStyle(node) }))
          .filter(({ style }) => {
            const seconds = (value: string) =>
              Math.max(...value.split(",").map((part) => Number.parseFloat(part) || 0));
            return (
              (style.animationName !== "none" && seconds(style.animationDuration) > 0.01) ||
              seconds(style.transitionDuration) > 0.01
            );
          })
          .map(({ node }) => (node as HTMLElement).className?.toString().slice(0, 80)),
      );
      expect(moving, `${url}: elements that still move`).toEqual([]);
    }
    await context.close();
  });
});
