// P9 in a real browser, on the offline stack's fixture data: a saved search checked daily,
// "Run now" bringing jobs that are new to the user (from a company board added in between),
// the New chip, badges and banner on Find jobs, the Overview tile, and the Job sources page
// with Adzuna, the Bundesagentur (off by default) and Indeed's alert import. The sample alert
// emails are dated November 2026, so their jobs are not "new" today: a job counts as new from
// when it was first seen (for an alert, when the email arrived).
// Saves test-results/screenshots/daily-*.png.

import { expect, test, type Page } from "@playwright/test";

import {
  SCREENSHOT_DIR,
  authStatus,
  ensureSignedIn,
  expectFillsWindow,
  ownAccount,
  watchPage,
} from "./helpers";

const ACCOUNT = ownAccount("daily");
const PORTALS = ["LinkedIn", "Stepstone", "XING", "Indeed"] as const;

async function savedPanel(page: Page) {
  await page.getByRole("button", { name: /^Saved searches/ }).click();
  const panel = page.getByRole("dialog", { name: "Saved searches" });
  await expect(panel).toBeVisible();
  return panel;
}

test("a daily saved search, Run now, and the new jobs it found", async ({ page, baseURL }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1280, height: 900 });
  const status = await authStatus(page);
  test.skip(!status.offline_mode, "This journey uses the fixture data of offline mode.");
  await ensureSignedIn(page, ACCOUNT);
  const problems = watchPage(page, baseURL ?? "");

  // 1. A search, saved and checked daily.
  // A broad search: the company board added later has a role the sample feed doesn't (a role
  // found by several sources is not new: it counts once).
  await page.goto("/jobs");
  await page.getByRole("textbox", { name: "Role or job title" }).fill("Android");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByTestId("search-status")).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(/\/jobs\?search=\d+/);
  const searchId = Number(new URL(page.url()).searchParams.get("search"));

  let panel = await savedPanel(page);
  await panel.getByRole("textbox", { name: "Save the search on screen as" }).fill("Android daily");
  await panel.getByRole("button", { name: "Save search" }).click();
  const row = panel.getByRole("list", { name: "Saved" }).getByTestId("saved-search");
  await expect(row).toHaveCount(1);
  const daily = row.getByRole("switch", { name: "Check daily" });
  await daily.click();
  await expect(daily).toBeChecked();
  await expect(row).toContainText("Next check");
  await page.screenshot({ path: `${SCREENSHOT_DIR}/daily-saved-search-menu.png` });
  await page.keyboard.press("Escape");

  // 2. Job sources: Adzuna's key state, the Bundesagentur off by default, four alert portals.
  await page.goto("/jobs/sources");
  await expect(page.getByRole("heading", { level: 1, name: "Job sources" })).toBeVisible();
  await expect(page.getByTestId("source-adzuna").getByTestId("adzuna-configured")).toHaveText(
    /Not configured|Key configured/,
  );
  const ba = page.getByTestId("source-arbeitsagentur");
  await expect(ba.getByTestId("off-by-default")).toBeVisible();
  await expect(ba.getByRole("switch", { name: /Search the Bundesagentur/ })).not.toBeChecked();
  await expect(ba.getByTestId("arbeitsagentur-terms")).toContainText("§2a(3)");
  await expect(
    page.getByRole("heading", { level: 2, name: "Daily alerts from job portals" }),
  ).toBeVisible();
  for (const portal of PORTALS) {
    const card = page.getByTestId(`source-${portal.toLowerCase()}`);
    const optIn = card.getByRole("switch", { name: `Import ${portal} job-alert emails` });
    await expect(optIn).not.toBeChecked();
    await optIn.click();
    await expect(optIn).toBeChecked();
  }
  await expect(
    page.getByTestId("source-indeed").getByRole("link", { name: /Indeed's alert settings/ }),
  ).toHaveAttribute("href", /^https:\/\/secure\.indeed\.com\//);
  await page.getByRole("button", { name: "Import sample alert emails (fixture data)" }).click();
  await expect(page.getByTestId("fixture-import-result")).toContainText("new listing");
  await expect(
    page.locator('[data-testid="fixture-import-table"] tr[data-portal="indeed"]').first(),
  ).toBeVisible();
  await expect(page.getByTestId("source-indeed").getByTestId("alert-state")).toContainText(
    "Last alert email:",
  );
  await page.screenshot({ path: `${SCREENSHOT_DIR}/daily-sources.png`, fullPage: true });

  // A company board, added between two runs: its jobs are first seen now.
  const greenhouse = page.getByTestId("source-greenhouse");
  await greenhouse.getByRole("textbox", { name: "Greenhouse board token" }).fill("nordlicht");
  await greenhouse.getByRole("button", { name: "Add board" }).click();
  await expect(greenhouse.getByTestId("greenhouse-board")).toHaveCount(1);

  // 3. Run now: the saved search runs again and finds the imported jobs as new.
  await page.goto(`/jobs?search=${searchId}`);
  await expect(page.getByTestId("search-status")).toBeVisible();
  panel = await savedPanel(page);
  await panel.getByRole("button", { name: "Run Android daily now" }).click();
  await expect(panel.getByTestId("last-run")).toContainText(/[1-9]\d* new jobs?/, {
    timeout: 30_000,
  });
  await page.keyboard.press("Escape");

  // 4. Overview counts them and opens Find jobs on that search, filtered to New.
  await page.goto("/overview");
  const tile = page.getByTestId("overview-new-jobs");
  await expect(tile).toHaveAttribute("href", `/jobs?search=${searchId}&new=1`);
  await expect(tile).not.toContainText(/New jobs today 0$/);
  await tile.click();
  await expect(page).toHaveURL(new RegExp(`/jobs\\?search=${searchId}&new=1`));

  // 5. Only the new ones, each with a New badge; the banner and the chip say how many.
  const chip = page.getByTestId("new-chip");
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  await expect(chip).toContainText(/New [1-9]/);
  const cards = page.getByTestId("result-card");
  await expect(cards.first()).toBeVisible();
  const shown = await cards.count();
  await expect(page.getByTestId("new-badge")).toHaveCount(shown);
  await expect(page.getByTestId("new-banner")).toContainText(/new jobs? since/);
  await expectFillsWindow(page, "Find jobs, new jobs");
  await page.screenshot({ path: `${SCREENSHOT_DIR}/daily-find-jobs-new.png` });

  // The chip off: every result again.
  await chip.click();
  await expect(page).not.toHaveURL(/new=1/);
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  await expect.poll(() => cards.count()).toBeGreaterThan(shown);

  // 6. Opened once, they are no longer new the next time.
  await page.reload();
  await expect(page.getByTestId("search-status")).toBeVisible();
  await expect(page.getByTestId("new-chip")).toContainText("New 0");
  await expect(page.getByTestId("new-badge")).toHaveCount(0);
  await expect(page.getByTestId("new-banner")).toHaveCount(0);

  problems.assertNone();
});
