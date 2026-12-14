// CV Studio in a real browser, against the real API in offline mode, with the synthetic CVs
// from data/fixtures/ats/ uploaded through the dropzone: the page drawn by pdf.js with the
// issue's place highlighted, each issue's fix applied or dismissed, the original kept,
// approval, export (Versions and the header's Export CV), the measured result and the
// downloads; a clean CV; a Word file; a scanned PDF; a fabricated metric refused; export
// before approval. Saves screenshots in test-results/screenshots/ats-*.png.
//
// The fixture folder is found next to web/ (`../data/fixtures/ats`); a copy of web/ elsewhere
// sets ATS_FIXTURE_DIR. Tests share one account and run one after another.

import { readFile } from "node:fs/promises";
import path from "node:path";

import { expect, test, type Download, type Locator, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, ensureSignedIn, expectFillsWindow, watchPage } from "./helpers";

const FIXTURES =
  process.env.ATS_FIXTURE_DIR ?? path.resolve(process.cwd(), "..", "data", "fixtures", "ats");
const fixture = (name: string): string => path.join(FIXTURES, name);

const TWO_COLUMN = "two_column_header_table.pdf";
const CLEAN = "clean_single_column.pdf";
const SCANNED = "scanned_image_only.pdf";
const WORD = "two_column_header_table.docx";

/** The four parseability edits the API proposes for the two-column CV. */
const EDITS = {
  columns: "Read the columns one after the other",
  contact: "Move contact details into the body",
  table: "Write the table as lines",
  heading: "Rename the heading to 'Work Experience'",
} as const;

test.describe.configure({ mode: "serial" });

async function expectNoSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "the page must not scroll sideways").toBeLessThanOrEqual(0);
}

/** Heading levels may go down by any amount but go up one step at a time. */
async function expectHeadingOrder(page: Page): Promise<void> {
  const levels = await page.evaluate(() =>
    [...document.querySelectorAll("main h1, main h2, main h3, main h4, main h5, main h6")]
      .filter((heading) => (heading as HTMLElement).offsetParent !== null)
      .map((heading) => Number(heading.tagName.slice(1))),
  );
  expect(levels[0], "the first heading in main is the page title").toBe(1);
  expect(levels.filter((level) => level === 1)).toHaveLength(1);
  levels.forEach((level, index) => {
    if (index === 0) return;
    expect(
      level - (levels[index - 1] ?? 0),
      `heading ${index + 1} of ${levels.join(",")}`,
    ).toBeLessThanOrEqual(1);
  });
}

/** No score, no percentage "ATS match", no promise — anywhere in the page's text. */
async function expectNoScore(page: Page): Promise<void> {
  const text = (await page.locator("main").innerText())
    // The API's disclaimer is the one place that names a score: to say there is none.
    .replace(/[^.]*no universal 'ATS score'[^.]*\./i, "");
  expect(text).not.toMatch(/\bscore\b/i);
  expect(text).not.toMatch(/\d\s?%\s*(ATS\s*)?match|ATS match|match (rate|percentage)/i);
  expect(text).not.toMatch(/guarantee(d|s)? (an|the|you)/i);
}

async function openStart(page: Page): Promise<void> {
  await page.goto("/cv");
  await expect(page.getByRole("heading", { level: 1, name: "CV Studio" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Start with your CV" })).toBeVisible();
}

/** Uploads a fixture through the dropzone's file input and waits for its review page. */
async function upload(page: Page, name: string): Promise<number> {
  await page.locator('input[type="file"]').first().setInputFiles(fixture(name));
  await page.waitForURL(/\/cv\/\d+/, { timeout: 30_000 });
  const id = Number(/\/cv\/(\d+)/.exec(page.url())?.[1]);
  expect(id).toBeGreaterThan(0);
  await expect(page.getByRole("heading", { level: 1, name: "CV Studio" })).toBeVisible();
  return id;
}

function tab(page: Page, name: RegExp): Locator {
  return page.getByRole("tab", { name });
}

function suggestion(page: Page, title: string): Locator {
  return page.locator("article[data-suggestion]").filter({
    has: page.getByRole("heading", { name: title, exact: true }),
  });
}

async function readDownload(download: Download): Promise<Buffer> {
  const file = await download.path();
  expect(file, "the download was saved").toBeTruthy();
  return readFile(file ?? "");
}

/** What has keyboard focus, as a user would name it. */
async function focused(page: Page): Promise<{ name: string; ring: boolean }> {
  return page.evaluate(() => {
    const element = document.activeElement as HTMLElement | null;
    if (!element || element === document.body) return { name: "", ring: false };
    const label =
      element.getAttribute("aria-label") ??
      (element as HTMLInputElement).labels?.[0]?.textContent ??
      element.textContent ??
      "";
    const style = window.getComputedStyle(element);
    const ring =
      element.matches(":focus-visible") &&
      ((style.outlineStyle !== "none" && Number.parseFloat(style.outlineWidth) > 0) ||
        style.boxShadow !== "none");
    return { name: label.trim(), ring };
  });
}

/** Presses Tab until the focused control's name matches. Fails when it is never reached. */
async function tabTo(page: Page, name: RegExp, limit = 80): Promise<void> {
  const passed: string[] = [];
  for (let step = 0; step < limit; step += 1) {
    await page.keyboard.press("Tab");
    const now = await focused(page);
    passed.push(now.name);
    if (name.test(now.name)) {
      expect(now.ring, `"${now.name}" shows a focus ring`).toBe(true);
      return;
    }
  }
  throw new Error(`Tab never reached ${String(name)}. Passed: ${passed.join(" | ")}`);
}

test.describe("ATS CV review (offline, synthetic CVs)", () => {
  test("two-column CV: the issue, edits one by one, approve, export, measured result", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");

    // 1. Start: upload is the obvious first action.
    await openStart(page);
    await expect(page.getByRole("button", { name: "Choose file" })).toBeVisible();
    await expectHeadingOrder(page);
    const documentId = await upload(page, TWO_COLUMN);

    // 2. The ATS review: the page beside the issues; the most severe issue is open.
    const summary = page.getByTestId("ats-summary");
    await expect(summary).toContainText(/\d+ checks? passed/);
    await expect(summary).toContainText("6 issues");
    const issues = page.getByRole("list", { name: "Issues" });
    const mixing = issues.locator('article[data-finding="reading_order"]');
    await expect(mixing.getByRole("heading")).toHaveText(
      "The stored text order mixes the columns. Blocks parsing.",
    );
    await expect(mixing.getByRole("button", { name: /^The stored text order/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await expect(mixing.getByText("Extracted", { exact: true })).toBeVisible();
    await expect(mixing).toContainText("Skills / Profile / Skill / Level");
    await expect(mixing.getByText("Suggested fix", { exact: true })).toBeVisible();
    // The rubric entry with its source link and the date it was read, behind Details.
    await mixing.getByText("Details and sources").click();
    await expect(mixing).toContainText(/Page 1, lines 5–8/);
    await expect(mixing.getByRole("link").first()).toHaveAttribute("href", /^https:\/\//);
    await expect(mixing.locator("time").first()).toHaveAttribute("datetime", /^\d{4}-\d{2}-\d{2}/);
    await expect(mixing).toContainText("Page read on");
    await expect(page.getByRole("list", { name: "Checks passed" })).toBeVisible();
    await expect(page.getByText(/no universal 'ATS score'/)).toBeVisible();
    await expectNoScore(page);
    await expectHeadingOrder(page);

    // The page itself, drawn by pdf.js; the contact issue's place is highlighted on it.
    await expect(page.getByRole("img", { name: `Page 1 of 1 of ${TWO_COLUMN}` })).toBeVisible({
      timeout: 15_000,
    });
    const contactIssue = issues.locator('article[data-finding="header_footer_contact"]');
    await contactIssue.getByRole("button", { name: /^Contact details/ }).click();
    await expect(page).toHaveURL(/issue=header_footer_contact/);
    await expect(page.getByTestId("cv-highlight")).toHaveCount(2);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-preview-highlight.png` });
    // A workspace page: the page preview and the review scroll on their own, the page does not.
    await expectFillsWindow(page, "CV Studio, ATS review");
    // An issue about the whole page has no exact place: nothing is marked.
    await issues
      .locator('article[data-finding="columns:page1"]')
      .getByRole("button")
      .first()
      .click();
    await expect(page.getByTestId("cv-highlight")).toHaveCount(0);
    await expect(page.getByTestId("cv-preview-unmarked")).toBeVisible();
    // Zoom and pages are labelled buttons.
    await page.getByRole("button", { name: "Zoom in" }).click();
    await expect(page.getByRole("toolbar", { name: "Page preview" })).toContainText("125%");

    // The issue's lines in the extracted text, in the parser's order; column jumps marked.
    await mixing.getByRole("button", { name: /^The stored text order/ }).click();
    await mixing.getByText("Details and sources").click();
    await mixing.getByRole("button", { name: /Show in the extracted text/ }).click();
    await expect(page).toHaveURL(/extracted=1/);
    await expect(page).toHaveURL(/lines=/);
    const extracted = page.getByRole("dialog", { name: "Extracted text" });
    const parserPane = extracted.getByTestId("ats-pane-parser");
    await expect(parserPane.locator('li[data-highlighted="true"]')).toHaveCount(4);
    await expect(extracted.getByTestId("ats-line-marks")).toContainText("11 lines jump");
    await expect(parserPane.locator('li[data-column-jump="true"]')).toHaveCount(11);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-issue-before.png` });
    // Compared with the page's own order, side by side.
    await extracted.getByText("Side by side", { exact: true }).click();
    await expect(extracted.getByTestId("ats-pane-page")).toBeVisible();
    await extracted.getByRole("button", { name: "Close the extracted text" }).click();
    await expect(extracted).toHaveCount(0);

    // 3. Fixes, one issue at a time: three applied, one dismissed.
    const apply = async (finding: string, title: string): Promise<void> => {
      const card = issues.locator(`article[data-finding="${finding}"]`);
      if ((await card.getByRole("button").first().getAttribute("aria-expanded")) !== "true") {
        await card.getByRole("button").first().click();
      }
      await card.getByRole("button", { name: `Apply fix: ${title}` }).click();
      await expect(card.getByTestId("cv-issue-outcome")).toContainText(/Fix applied: revision \d/);
      await expect(card.getByTestId("cv-issue-outcome")).toContainText(
        "Your original file is kept.",
      );
    };
    await apply("reading_order", EDITS.columns);
    await apply("header_footer_contact", EDITS.contact);
    await apply("table:1", EDITS.table);
    const headingIssue = issues.locator('article[data-finding="heading:23"]');
    await headingIssue.getByRole("button").first().click();
    await headingIssue.getByRole("button", { name: `Dismiss: ${EDITS.heading}` }).click();
    await expect(headingIssue.getByTestId("cv-issue-outcome")).toContainText("Dismissed.");

    // Versions: every edit has a decision, side by side; the original is kept.
    await tab(page, /^Versions/).click();
    await expect(page).toHaveURL(/tab=versions/);
    await expect(page.getByTestId("ats-status")).toContainText("Current revision: 4");
    await expect(page.getByTestId("ats-edits-status-line")).toContainText(
      "Every edit has a decision",
    );
    const columns = suggestion(page, EDITS.columns);
    await expect(columns).toHaveAttribute("data-status", "accepted");
    await expect(columns.getByText("Current text", { exact: true })).toBeVisible();
    await expect(columns.getByText("Proposed text", { exact: true })).toBeVisible();
    await expectFillsWindow(page, "CV Studio, Versions");
    const heading = suggestion(page, EDITS.heading);
    await expect(heading).toHaveAttribute("data-status", "rejected");
    await expect(heading).toContainText("Rejected: not in your CV");
    await columns.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-edit-side-by-side.png` });

    const history = page.getByTestId("ats-revisions");
    await expect(history.locator('li[data-revision="1"]')).toContainText(
      "Original: kept as uploaded",
    );
    await expect(history.locator('li[data-head="true"]')).toHaveAttribute("data-revision", "4");
    await history.getByRole("button", { name: "View text of revision 1" }).click();
    await expect(page.getByTestId("ats-revision-text-1")).toContainText("Where I've Worked");
    await history.getByRole("button", { name: "View text of revision 4" }).click();
    const current = page.getByTestId("ats-revision-text-4");
    await expect(current).toContainText("Where I've Worked");
    await expect(current).not.toContainText("Work Experience");

    // 4. Approve, then export: not offered before the approval, here or in the header.
    await expect(page.getByTestId("ats-export-unavailable")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Export approved/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Export CV" }).click();
    await expect(page.getByRole("menuitem", { name: "Open Versions to approve" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "PDF" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Approve revision 4" }).click();
    await expect(page.getByTestId("ats-approval-status")).toContainText("Revision 4 is approved");
    await expect(page.getByTestId("ats-status")).toContainText("approved");
    await page.getByRole("button", { name: "Export approved revision 4" }).click();

    // 5. The measured result afterwards.
    const report = page.getByTestId("ats-verification-report");
    await expect(report).toBeVisible({ timeout: 30_000 });
    await expect(report.getByRole("heading", { level: 2 })).toHaveText(
      "Verification report for revision 4",
    );
    for (const type of ["docx", "pdf"]) {
      const file = report.locator(`article[data-export-file="${type}"]`);
      await expect(file.locator('[data-check="order"]')).toContainText("Preserved");
      const facts = (await file.locator('[data-check="facts"]').innerText()).trim();
      const [found, total] = /(\d+) of (\d+) found/.exec(facts)?.slice(1).map(Number) ?? [];
      expect(total, `${type}: approved facts counted`).toBeGreaterThan(0);
      expect(found, `${type}: every approved fact found`).toBe(total);
    }
    const switches = report.locator('tr[data-measure="column_switches"]');
    await expect(switches.locator("td").first()).toHaveText("11");
    await expect(switches.locator('td[data-after="pdf"]')).toHaveText("0");
    await expect(switches.locator('td[data-after="docx"]')).toHaveText("0");
    // The rejected edit is listed as not applied.
    await expect(report.getByTestId("ats-not-applied")).toContainText(EDITS.heading);
    await expectNoScore(page);
    await report.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-verification-after.png` });

    // 6. Both downloads arrive, are not empty and are what they say.
    const files: Record<string, Buffer> = {};
    for (const type of ["docx", "pdf"]) {
      const button = report
        .locator(`article[data-export-file="${type}"]`)
        .getByRole("button", { name: /^Download / });
      const [download] = await Promise.all([page.waitForEvent("download"), button.click()]);
      expect(download.suggestedFilename()).toMatch(new RegExp(`\\.${type}$`));
      files[type] = await readDownload(download);
    }
    expect(files.pdf?.length ?? 0).toBeGreaterThan(1000);
    expect(files.docx?.length ?? 0).toBeGreaterThan(1000);
    expect(files.pdf?.subarray(0, 4).toString("latin1")).toBe("%PDF");
    expect(files.docx?.subarray(0, 2).toString("latin1")).toBe("PK");
    // The header's Export CV gives the same approved revision's file.
    await page.getByRole("button", { name: "Export CV" }).click();
    await expect(page.getByText("Approved revision 4", { exact: true })).toBeVisible();
    const [fromHeader] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("menuitem", { name: "Word (.docx)" }).click(),
    ]);
    expect((await readDownload(fromHeader)).equals(files.docx ?? Buffer.alloc(0))).toBe(true);

    // 7. Reload: the same state, read from the server.
    await page.reload();
    await expect(page).toHaveURL(new RegExp(`/cv/${documentId}\\?.*tab=versions`));
    await expect(page.getByTestId("ats-status")).toContainText("Current revision: 4");
    await expect(page.getByTestId("ats-approval-status")).toContainText("Revision 4 is approved");
    await expect(report).toBeVisible();
    await expect(switches.locator('td[data-after="pdf"]')).toHaveText("0");
    await expect(suggestion(page, EDITS.heading)).toHaveAttribute("data-status", "rejected");
    await expect(suggestion(page, EDITS.columns)).toHaveAttribute("data-status", "accepted");
    await expect(
      page.getByTestId("ats-revisions").locator('li[data-approved="true"]'),
    ).toHaveAttribute("data-revision", "4");

    // The review is listed on the start page with its approved revision.
    await page.getByRole("button", { name: "More actions for this CV" }).click();
    await page.getByRole("menuitem", { name: "All reviews" }).click();
    const row = page.locator(`li[data-document="${documentId}"]`);
    await expect(row).toContainText(TWO_COLUMN);
    await expect(row).toContainText("Has an approved revision");
    problems.assertNone();
  });

  test("clean single-column CV: nothing blocks parsing, export as is", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openStart(page);
    await upload(page, CLEAN);

    await expect(page.getByTestId("ats-summary")).toContainText("no issues");
    await expect(page.getByTestId("ats-no-parseability-findings")).toBeVisible();
    await expect(page.getByRole("list", { name: "Issues" })).toHaveCount(0);
    await expect(page.getByRole("img", { name: `Page 1 of 1 of ${CLEAN}` })).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByTestId("cv-highlight")).toHaveCount(0);
    await expectNoScore(page);
    await tab(page, /^Versions/).click();
    await expect(page).toHaveURL(/tab=versions/);
    await page.getByRole("button", { name: "Approve revision 1" }).click();
    await page.getByRole("button", { name: "Export approved revision 1" }).click();
    const report = page.getByTestId("ats-verification-report");
    await expect(report).toBeVisible({ timeout: 30_000 });
    await expect(report).toHaveAttribute("data-passed", "true");
    for (const type of ["docx", "pdf"]) {
      await expect(
        report.locator(`article[data-export-file="${type}"] [data-check="blocking"]`),
      ).toContainText("0 findings in this file");
    }
    problems.assertNone();
  });

  test("a Word file from Find jobs' Tailor my CV: Tailor to job, then the reading-order page", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    // The address Find jobs' "Tailor my CV" opens (the listing need not be on the board).
    await page.goto("/cv?tab=tailor&listing=999999");
    await expect(page.getByTestId("ats-carried-job")).toContainText("Tailor to job");
    const documentId = await upload(page, WORD);
    await expect(page).toHaveURL(new RegExp(`/cv/${documentId}\\?tab=tailor&listing=999999`));
    await expect(tab(page, /^Tailor to job/)).toHaveAttribute("aria-selected", "true");
    await expectFillsWindow(page, "CV Studio, Tailor to job");

    // A Word file has no fixed pages: its text in parser order, styled as a page.
    await tab(page, /^ATS review/).click();
    const pageView = page.getByTestId("cv-reading-order-page");
    await expect(pageView).toBeVisible();
    await expect(pageView.locator("li[data-highlighted]").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Zoom in" })).toHaveCount(0);
    await expect(page.getByTestId("cv-highlight")).toHaveCount(0);
    await expectNoScore(page);
    await expectHeadingOrder(page);
    // No PDF was asked for: the endpoint answers 404 for a Word file.
    const original = await page.request.get(`/api/v1/ats/documents/${documentId}/file`);
    expect(original.status()).toBe(404);
    problems.assertNone();
  });

  test("scanned PDF: the explanation and how to fix it, no review", async ({ page, baseURL }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openStart(page);
    await upload(page, SCANNED);

    const scanned = page.getByTestId("ats-scanned");
    await expect(scanned).toContainText("This file has no readable text, so it was not reviewed");
    await expect(
      page.getByRole("heading", { name: "How to provide a text-based version" }),
    ).toBeVisible();
    expect(await scanned.locator("ol li").count()).toBeGreaterThan(0);
    await expect(scanned.getByText("Upload a text-based version").first()).toBeVisible();
    // Nothing that would look like a review.
    await expect(page.getByRole("tablist", { name: "CV Studio" })).toHaveCount(0);
    await expect(page.getByTestId("ats-status")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^(Approve|Export|Accept|Apply)/ })).toHaveCount(
      0,
    );
    await expectNoScore(page);
    await expectHeadingOrder(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-scanned.png`, fullPage: true });
    problems.assertNone();
  });

  test("own wording with a fabricated metric is refused; export needs approval", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openStart(page);
    const documentId = await upload(page, TWO_COLUMN);

    // (e) Before any approval the export is not offered, and the API refuses it as well.
    await tab(page, /^Versions/).click();
    await expect(page.getByTestId("ats-export-unavailable")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Export approved/ })).toHaveCount(0);
    const revisions = await page.request.get(`/api/v1/ats/documents/${documentId}/revisions`);
    const [head] = (await revisions.json()) as { id: number; is_head: boolean }[];
    const refused = await page.request.post(`/api/v1/ats/revisions/${head?.id}/exports`, {
      headers: { "X-Requested-With": "jobcopilot" },
    });
    expect(refused.status()).toBe(409);
    expect(((await refused.json()) as { error: { code: string } }).error.code).toBe(
      "revision_not_approved",
    );

    // (d) A figure that is not in the CV is refused and named; the text is kept.
    const form = page.getByTestId("ats-own-wording");
    const line = form.getByRole("combobox", { name: "Line to reword" });
    const option = line.locator("option", { hasText: "Cut nightly pipeline runtime by 42%" });
    await line.selectOption((await option.getAttribute("value")) ?? "");
    const typed = "- Cut nightly pipeline runtime by 97% and saved 2 million euros.";
    const field = form.getByRole("textbox", { name: "Your wording" });
    await field.fill(typed);
    await form.getByRole("button", { name: "Check and add as an edit" }).click();
    const unsupported = form.getByTestId("ats-unsupported");
    await expect(unsupported).toBeVisible();
    await expect(unsupported).toContainText("Not in your CV");
    // The API names the figure without its unit: "97".
    await expect(unsupported.getByRole("listitem").filter({ hasText: /^97$/ })).toHaveCount(1);
    await expect(field).toHaveValue(typed);
    await expect(field).toHaveAttribute("aria-invalid", "true");
    // Nothing was added.
    await expect(page.getByRole("list", { name: "Your own wording" })).toHaveCount(0);
    // The unsent wording survives a reload.
    await page.reload();
    await expect(page.getByTestId("ats-own-wording").getByRole("textbox")).toHaveValue(typed);
    // The browser logs the refusal (HTTP 422) it was asked to show; that one line is expected.
    const refusals = problems.found.filter((line) => /status of 422\b/.test(line));
    expect(refusals).toHaveLength(1);
    problems.found.splice(
      0,
      problems.found.length,
      ...problems.found.filter((line) => !refusals.includes(line)),
    );
    problems.assertNone();
  });

  test("keyboard only: upload, then the first issue's fix", async ({ page, baseURL }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openStart(page);

    // No mouse from here on: the file chooser opens from the keyboard.
    await tabTo(page, /^Choose file$/);
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      page.keyboard.press("Enter"),
    ]);
    await chooser.setFiles(fixture(TWO_COLUMN));
    await page.waitForURL(/\/cv\/\d+/, { timeout: 30_000 });
    await expect(page.getByTestId("ats-summary")).toBeVisible();

    // The zoom and page buttons are reached and named on the way.
    await tabTo(page, /^Zoom in$/);
    await tabTo(page, /^Apply fix/);
    expect((await focused(page)).name).toBe(`Apply fix: ${EDITS.columns}`);
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("cv-issue-outcome")).toContainText("Fix applied: revision 2");
    await page.goto(page.url().replace(/\?.*$/, "") + "?tab=versions");
    await expect(suggestion(page, EDITS.columns)).toHaveAttribute("data-status", "accepted");
    problems.assertNone();
  });

  test("narrow screen (390 px): the review fits", async ({ page, baseURL }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width: 390, height: 844 });
    await ensureSignedIn(page);
    const problems = watchPage(page, baseURL ?? "");
    await openStart(page);
    await expectNoSidewaysScroll(page);
    await upload(page, TWO_COLUMN);

    await expect(page.getByTestId("ats-summary")).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-mobile.png`, fullPage: true });
    await page.getByRole("button", { name: "View extracted text" }).click();
    await expect(page.getByTestId("ats-pane-parser")).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.getByRole("button", { name: "Close the extracted text" }).click();
    await tab(page, /^Versions/).click();
    await expect(suggestion(page, EDITS.columns)).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-mobile-edits.png`, fullPage: true });
    await expect(page.getByRole("button", { name: "Approve revision 1" })).toBeVisible();
    await expectNoSidewaysScroll(page);

    // Dark mode reads the same.
    await page.getByRole("button", { name: "Switch to dark theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await tab(page, /^ATS review/).click();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/ats-mobile-dark.png`, fullPage: true });
    await page.getByRole("button", { name: "Switch to light theme" }).click();
    problems.assertNone();
  });
});
