// The Jobs pages in a real browser, against the real API in offline mode (fixture data only):
// search, sources, alert import, cross-posting groups, and the rule that opening an application
// link never marks a job as applied. Saves screenshots in test-results/screenshots/discovery-*.png.
//
// Needs a fresh offline stack (see playwright.config.ts): the journey counts on an account
// that has no searches and no listings yet. The tests run in file order and build on it.

import { expect, test, type BrowserContext, type Locator, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, authStatus, ensureSignedIn, ownAccount, watchPage } from "./helpers";

// One account for this file: the journey expects a board with none of the fixture roles on it.
const ACCOUNT = ownAccount("discovery");

const ROLE_COMPANY = "Nordlicht Mobility";
const PORTALS = ["LinkedIn", "Stepstone", "XING"] as const;

interface BoardCard {
  id: number;
  status: string;
  listing_id: number | null;
}

interface Board {
  columns: { status: string; cards: BoardCard[] }[];
}

test.describe.configure({ mode: "serial" });

/** Links the user opens lead to other websites. They are answered here, never by the network. */
async function stubOtherSites(context: BrowserContext): Promise<void> {
  await context.route(
    (url) => url.hostname !== "127.0.0.1" && url.hostname !== "localhost",
    (route) =>
      route.fulfill({
        status: 200,
        contentType: "text/html",
        body: "<!doctype html><title>Stub</title><p>Another website (stubbed in the test).</p>",
      }),
  );
}

/** Records every request that starts a search, so a test can prove that none was started. */
function countSearchStarts(page: Page): string[] {
  const starts: string[] = [];
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname === "/api/v1/discovery/searches"
    ) {
      starts.push(request.url());
    }
  });
  return starts;
}

async function board(page: Page): Promise<Record<string, BoardCard[]>> {
  const response = await page.request.get("/api/v1/jobs/board");
  expect(response.ok(), "GET /api/v1/jobs/board").toBe(true);
  const body = (await response.json()) as Board;
  return Object.fromEntries(body.columns.map((column) => [column.status, column.cards]));
}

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

async function openJobs(page: Page): Promise<void> {
  await page.goto("/jobs");
  await expect(page.getByRole("heading", { level: 1, name: "Find jobs" })).toBeVisible();
}

/** The one card of the role that several sources carry. */
function groupedCard(page: Page): Locator {
  return page
    .getByTestId("listing-card")
    .filter({ has: page.getByTestId("other-sources") })
    .filter({ hasText: ROLE_COMPANY })
    .filter({ hasText: "Senior Android Engineer" });
}

/** What has keyboard focus, as a user would name it. */
async function focused(page: Page): Promise<{ name: string; tag: string; ring: boolean }> {
  return page.evaluate(() => {
    const element = document.activeElement as HTMLElement | null;
    if (!element || element === document.body) return { name: "", tag: "", ring: false };
    const labelledBy = element.getAttribute("aria-labelledby");
    const label =
      element.getAttribute("aria-label") ??
      (labelledBy ? document.getElementById(labelledBy.split(" ")[0] ?? "")?.textContent : null) ??
      (element as HTMLInputElement).labels?.[0]?.textContent ??
      element.textContent ??
      "";
    const style = window.getComputedStyle(element);
    // Text fields and selects show focus with their border (checked separately in the test).
    const field =
      element instanceof HTMLSelectElement ||
      element instanceof HTMLTextAreaElement ||
      (element instanceof HTMLInputElement && !["checkbox", "radio"].includes(element.type));
    const ring =
      element.matches(":focus-visible") &&
      (field ||
        (style.outlineStyle !== "none" && Number.parseFloat(style.outlineWidth) > 0) ||
        style.boxShadow !== "none");
    return { name: label.trim(), tag: element.tagName.toLowerCase(), ring };
  });
}

/** Presses Tab until the focused control's name matches. Fails when it is never reached. */
async function tabTo(page: Page, name: RegExp, limit = 90): Promise<string[]> {
  const passed: string[] = [];
  for (let step = 0; step < limit; step += 1) {
    await page.keyboard.press("Tab");
    const now = await focused(page);
    passed.push(now.name);
    if (name.test(now.name)) {
      expect(now.ring, `"${now.name}" shows a focus ring`).toBe(true);
      return passed;
    }
  }
  throw new Error(`Tab never reached ${String(name)}. Passed: ${passed.join(" | ")}`);
}

test.describe("job discovery (offline fixture data)", () => {
  test("search, import alerts, one card per role, apply link is not an application", async ({
    page,
    context,
    baseURL,
  }) => {
    test.setTimeout(180_000);
    await stubOtherSites(context);
    await page.setViewportSize({ width: 1280, height: 900 });
    const status = await authStatus(page);
    test.skip(!status.offline_mode, "This journey uses the fixture data of offline mode.");
    await ensureSignedIn(page, ACCOUNT);
    const problems = watchPage(page, baseURL ?? "");
    const searchStarts = countSearchStarts(page);

    // 1. An empty page offers one obvious first action and starts nothing by itself.
    await openJobs(page);
    await expect(page.getByRole("heading", { name: "No search yet" })).toBeVisible();
    expect(searchStarts).toHaveLength(0);

    // 2. The example fills the form; every field stays editable; the search is the user's click.
    await page.getByRole("button", { name: "Use the example", exact: true }).click();
    const roleField = page.getByRole("textbox", { name: "Role or job title" });
    await expect(roleField).toHaveValue("Senior Android Engineer");
    await expect(roleField).toBeEditable();
    await expect(page.getByRole("textbox", { name: "Locations" })).toHaveValue("Berlin");
    await expect(page.getByRole("textbox", { name: "Locations" })).toBeEditable();
    await expect(page.getByRole("combobox", { name: "Posted within" })).toBeEnabled();
    expect(searchStarts).toHaveLength(0);
    await page.getByRole("button", { name: "Search jobs" }).click();

    // 3. Results: labelled as fixture data, with the sources and their state above them.
    const summary = page.getByTestId("search-summary");
    await expect(summary).toBeVisible({ timeout: 30_000 });
    await expect(summary.getByTestId("result-origin")).toHaveText(/Fixture data/);
    await expect(summary.getByTestId("fixture-notice")).toBeVisible();
    await expect(summary).toContainText("Senior Android Engineer · Berlin or remote in Germany");
    await expect(summary.getByRole("heading", { name: "Enabled sources (1)" })).toBeVisible();
    const arbeitnow = summary.locator('[data-testid="source-status"][data-source-id="arbeitnow"]');
    await expect(arbeitnow).toHaveAttribute("data-status", "ok");
    await expect(arbeitnow).toContainText(/Last successful fetch/i);
    await expect(summary.getByTestId("attribution")).toContainText("Arbeitnow");
    await expect(page.getByTestId("result-count")).toHaveText(/^7 results/);
    const cards = page.getByTestId("listing-card");
    await expect(cards).toHaveCount(7);
    for (const card of await cards.all()) {
      await expect(card).toHaveAttribute("data-source-kind", "live_search");
      await expect(card).toContainText("Live search");
      await expect(card).toContainText("Fixture data");
    }
    expect(searchStarts).toHaveLength(1);
    await expectHeadingOrder(page);

    // A posting whose link the server rejected is explained and not rendered as a link.
    const rejected = cards.filter({ hasText: "Glühwurm Games" });
    await expect(rejected).toHaveCount(1);
    await expect(rejected.getByTestId("link-problem")).toBeVisible();
    await expect(rejected.getByRole("button", { name: /^Open original posting/ })).toHaveCount(0);
    await expect(rejected.getByRole("link", { name: /posting/i })).toHaveCount(0);

    // 4. Sources: honest about the portals; a company board; alert import is opt-in.
    await page.getByRole("link", { name: "Set up sources" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Job sources" })).toBeVisible();
    await expect(page.getByTestId("offline-sources-note")).toBeVisible();
    await expect(page.getByTestId("source-arbeitnow").getByTestId("attribution")).toContainText(
      "Arbeitnow",
    );
    for (const portal of PORTALS) {
      const card = page.getByTestId(`source-${portal.toLowerCase()}`);
      await expect(card.getByTestId("no-live-search")).toHaveText(/No integrated live search/);
      await expect(card.getByRole("switch")).not.toBeChecked();
      // Navigation for the user, labelled as such, and never opened by the app itself.
      const link = card.getByRole("link", { name: new RegExp(`Continue searching on ${portal}`) });
      await expect(link).toHaveAttribute("href", /^https:\/\//);
      await expect(link).toHaveAttribute("target", "_blank");
      await expect(card.getByTestId("portal-link")).toContainText("not a search result");
    }
    await expect(page.getByTestId("source-xing").getByTestId("access-unverified")).toContainText(
      "could not be verified",
    );
    await expectHeadingOrder(page);

    // A company board on Greenhouse: an error at the field, then the sample board.
    const greenhouse = page.getByTestId("source-greenhouse");
    await expect(greenhouse).toContainText("Company-specific coverage");
    const token = greenhouse.getByRole("textbox", { name: "Greenhouse board token" });
    await token.fill("not a board!");
    await greenhouse.getByRole("button", { name: "Add board" }).click();
    await expect(token).toHaveAttribute("aria-invalid", "true");
    await token.fill("nordlicht");
    await greenhouse.getByRole("button", { name: "Add board" }).click();
    await expect(greenhouse.getByTestId("greenhouse-board")).toHaveCount(1);
    await expect(greenhouse.getByTestId("greenhouse-board")).toContainText(ROLE_COMPANY);

    // Nothing is imported for a portal that was not switched on.
    const fixtures = page.getByTestId("fixture-import");
    const importButton = fixtures.getByRole("button", {
      name: "Import sample alert emails (fixture data)",
    });
    await importButton.click();
    await expect(fixtures.getByTestId("fixture-import-result")).toContainText(
      "Switch on alert import for",
    );
    let imported = await page.request.get(
      "/api/v1/discovery/listings?source_kind=imported_alert&page_size=50",
    );
    expect(((await imported.json()) as { total: number }).total).toBe(0);

    for (const portal of PORTALS) {
      const card = page.getByTestId(`source-${portal.toLowerCase()}`);
      // Mantine's switch input lies over its label text, so the switch itself is the target.
      // It shows the server's state: it turns on once the opt-in was stored.
      const optIn = card.getByRole("switch", { name: `Import ${portal} job-alert emails` });
      await optIn.click();
      await expect(optIn).toBeChecked();
    }

    // First import adds the listings; a second import adds nothing. (Two jobs appear in a
    // second alert email of the same portal: the later email updates that listing.)
    await importButton.click();
    await expect(fixtures.getByTestId("fixture-import-result")).toContainText(
      "12 new listings, 2 updated.",
    );
    for (const portal of PORTALS) {
      await expect(
        fixtures
          .locator(`tr[data-portal="${portal.toLowerCase()}"][data-status="imported"]`)
          .first(),
      ).toBeVisible();
    }
    await importButton.click();
    await expect(fixtures.getByTestId("fixture-import-result")).toContainText(
      "Nothing new was added.",
    );
    await expect(fixtures.locator('tr[data-status="imported"]')).toHaveCount(0);
    imported = await page.request.get(
      "/api/v1/discovery/listings?source_kind=imported_alert&page_size=50",
    );
    expect(((await imported.json()) as { total: number }).total).toBe(12);
    // A full-page capture draws the fixed header where the page is scrolled to: start at the top.
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: `${SCREENSHOT_DIR}/discovery-sources.png`, fullPage: true });

    // 5. The imported listings are labelled "Imported alert" (and fixture data).
    await fixtures.getByRole("link", { name: "See the imported listings" }).click();
    await expect(page).toHaveURL(/\/jobs\?view=saved/);
    await expect(page.getByTestId("listing-count")).toContainText("12 listings");
    const importedCards = page.getByTestId("listing-card");
    await expect(importedCards).toHaveCount(12);
    for (const card of await importedCards.all()) {
      await expect(card).toHaveAttribute("data-source-kind", "imported_alert");
      await expect(card).toContainText("Imported alert");
      await expect(card).toContainText("Fixture data");
    }
    // What an alert email did not say is labelled, not left blank.
    await expect(importedCards.first().getByText("Not provided").first()).toBeVisible();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/discovery-imported.png`, fullPage: true });

    // 6. Back on the search: the latest search is shown again, and no search was started.
    await page.getByRole("tab", { name: "Search", exact: true }).click();
    await expect(summary).toBeVisible();
    await expect(page.getByTestId("result-count")).toHaveText(/^7 results/);
    expect(searchStarts).toHaveLength(1);
    // The role that the alert emails also carry is still ONE card, now naming its other sources.
    await expect(groupedCard(page)).toHaveCount(1);
    await expect(groupedCard(page).getByTestId("other-sources")).toContainText(
      "One role, 4 sources.",
    );

    // Searching again (the user's click) now also asks the company board, and includes the
    // imported alert listings that match: 7 Arbeitnow + 1 Greenhouse + 4 alerts = 12 cards,
    // the Nordlicht role still one card with 5 sources.
    await page.getByRole("button", { name: "Search jobs" }).click();
    await expect(summary.getByRole("heading", { name: "Enabled sources (2)" })).toBeVisible({
      timeout: 30_000,
    });
    await expect(page.getByTestId("result-count")).toHaveText(/^12 results/);
    await expect(page.getByTestId("listing-card")).toHaveCount(12);
    expect(searchStarts).toHaveLength(2);
    // The company-scoped source says what it covers.
    await expect(summary).toContainText(`Only jobs of ${ROLE_COMPANY}`);
    const role = groupedCard(page);
    await expect(role).toHaveCount(1);
    const others = role.getByTestId("other-sources");
    await expect(others).toContainText("One role, 5 sources.");
    const named = ["Arbeitnow", "Greenhouse", "LinkedIn", "Stepstone", "XING"];
    const roleText = (await role.innerText()).replace(/\s+/g, " ");
    for (const source of named) expect(roleText, `the card names ${source}`).toContain(source);
    await expect(others.getByRole("listitem")).toHaveCount(4);
    await expect(others).toContainText("imported alert");
    const listingId = Number(await role.getAttribute("data-listing-id"));
    expect(listingId).toBeGreaterThan(0);

    // 7. Save it: the card says so and links to the board.
    await expect(role).toHaveAttribute("data-board-status", "none");
    expect((await board(page)).saved).toHaveLength(0);
    await role.getByRole("button", { name: /^Save to board/ }).click();
    await expect(role).toHaveAttribute("data-board-status", "saved");
    await expect(role.getByTestId("board-status")).toContainText("On your board");
    await expect(role.getByTestId("board-status")).toContainText("Saved");
    await expect(role.getByRole("link", { name: /Open the board/ })).toHaveAttribute(
      "href",
      "/board",
    );
    await expect(role.getByRole("button", { name: /^Save to board/ })).toHaveCount(0);
    let columns = await board(page);
    expect(columns.saved?.map((card) => card.listing_id)).toEqual([listingId]);
    expect(columns.applied).toHaveLength(0);

    // 8. Opening the application link opens a tab and does NOT mark the job as applied.
    const [applyTab] = await Promise.all([
      page.waitForEvent("popup"),
      role.getByRole("button", { name: /^Open application link/ }).click(),
    ]);
    await applyTab.waitForURL(/^https:\/\//);
    expect(new URL(applyTab.url()).hostname).not.toBe("127.0.0.1");
    expect(await applyTab.evaluate(() => window.opener)).toBeNull();
    await applyTab.close();
    await expect(role.getByTestId("apply-note")).toContainText(
      /Application link opened .* not marked as applied/,
    );
    await expect(role).toHaveAttribute("data-board-status", "saved");
    await expect(role.getByTestId("board-status")).toContainText("Saved");
    columns = await board(page);
    expect(columns.saved?.map((card) => card.listing_id)).toEqual([listingId]);
    expect(columns.applied).toHaveLength(0);

    // 9. Only the explicit confirmation moves it to Applied — and it can be declined.
    await role.getByRole("button", { name: /^I submitted my application/ }).click();
    const dialog = page.getByRole("dialog", { name: "Did you submit this application?" });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Not yet" }).click();
    await expect(dialog).toBeHidden();
    await expect(role).toHaveAttribute("data-board-status", "saved");
    expect((await board(page)).applied).toHaveLength(0);

    await role.getByRole("button", { name: /^I submitted my application/ }).click();
    await dialog.getByRole("button", { name: "Yes, mark as applied" }).click();
    await expect(role).toHaveAttribute("data-board-status", "applied");
    await expect(role.getByTestId("board-status")).toContainText("Applied");
    await expect(role.getByTestId("apply-note")).toContainText("You confirmed this application");
    await expect(role.getByRole("button", { name: /^I submitted my application/ })).toHaveCount(0);
    columns = await board(page);
    expect(columns.applied?.map((card) => card.listing_id)).toEqual([listingId]);
    expect(columns.saved).toHaveLength(0);

    // 10. Reload: everything is still there, and no search was started.
    await page.reload();
    await expect(summary).toBeVisible();
    await expect(page.getByTestId("result-count")).toHaveText(/^12 results/);
    await expect(groupedCard(page)).toHaveCount(1);
    await expect(groupedCard(page)).toHaveAttribute("data-board-status", "applied");
    await expect(groupedCard(page).getByTestId("other-sources")).toContainText(
      "One role, 5 sources.",
    );
    await expect(roleField).toHaveValue("Senior Android Engineer");
    expect(searchStarts).toHaveLength(2);
    await expectHeadingOrder(page);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/discovery-desktop.png`, fullPage: true });

    // The same page in the dark theme.
    await page.getByRole("button", { name: "Switch to dark theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await page.screenshot({ path: `${SCREENSHOT_DIR}/discovery-desktop-dark.png`, fullPage: true });
    await page.getByRole("button", { name: "Switch to light theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");

    await page.getByRole("tab", { name: "Saved and imported" }).click();
    await expect(page.getByTestId("listing-count")).toContainText("listings");
    await page.getByRole("combobox", { name: "Origin" }).selectOption("imported_alert");
    await expect(page.getByTestId("listing-count")).toContainText("12 listings");

    await page.goto("/jobs/sources");
    for (const portal of PORTALS) {
      await expect(
        page.getByTestId(`source-${portal.toLowerCase()}`).getByRole("switch"),
      ).toBeChecked();
    }
    await expect(page.getByTestId("greenhouse-board")).toHaveCount(1);
    expect(searchStarts).toHaveLength(2);
    problems.assertNone();
  });

  test("a refresh during a search resumes the same run", async ({ page, context, baseURL }) => {
    test.setTimeout(90_000);
    await stubOtherSites(context);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page, ACCOUNT);
    const problems = watchPage(page, baseURL ?? "");
    const searchStarts = countSearchStarts(page);

    // The fixture search finishes within a moment. To have a search "in flight" long enough
    // to reload the page, the run's status is reported as still running until released. The
    // run itself is real: started by the click, stored and finished by the server.
    let held = true;
    await page.route("**/api/v1/runs/*", async (route) => {
      if (route.request().method() !== "GET" || !held) return route.fallback();
      const response = await route.fetch();
      const run = (await response.json()) as Record<string, unknown>;
      await route.fulfill({
        response,
        json: { ...run, status: "running", result: null, finished_at: null },
      });
    });

    await openJobs(page);
    await expect(page.getByTestId("search-summary")).toBeVisible();
    await page.getByRole("button", { name: "Search jobs" }).click();
    const progress = page.getByRole("region", { name: "Searching job sources" });
    await expect(progress).toHaveAttribute("data-run-status", "running");
    const runId = await progress.getAttribute("data-run-id");
    expect(runId).toBeTruthy();
    expect(searchStarts).toHaveLength(1);

    await page.reload();
    await expect(progress).toHaveAttribute("data-run-status", "running");
    await expect(progress).toHaveAttribute("data-run-id", runId ?? "");
    await expect(page.getByRole("button", { name: "Search jobs" })).toBeDisabled();
    // The form still shows what is being searched for.
    await expect(page.getByRole("textbox", { name: "Role or job title" })).toHaveValue(
      "Senior Android Engineer",
    );
    expect(searchStarts).toHaveLength(1);

    held = false;
    await expect(progress).toBeHidden({ timeout: 30_000 });
    await expect(page.getByTestId("search-summary")).toBeVisible();
    await expect(page.getByTestId("result-count")).toHaveText(/^12 results/);
    await expect(page.getByRole("button", { name: "Search jobs" })).toBeEnabled();
    await expect(groupedCard(page)).toHaveAttribute("data-board-status", "applied");
    expect(searchStarts).toHaveLength(1);
    problems.assertNone();
  });

  test("keyboard only: from the search form to the first card action", async ({
    page,
    context,
    baseURL,
  }) => {
    test.setTimeout(90_000);
    await stubOtherSites(context);
    await page.setViewportSize({ width: 1280, height: 900 });
    await ensureSignedIn(page, ACCOUNT);
    const problems = watchPage(page, baseURL ?? "");
    const searchStarts = countSearchStarts(page);
    await openJobs(page);
    await expect(page.getByTestId("search-summary")).toBeVisible();

    // No mouse from here on.
    await tabTo(page, /^Role or job title/);
    // A focused text field looks different from one that is not focused.
    const borders = await page.evaluate(() => {
      const inputs = [...document.querySelectorAll<HTMLInputElement>('main input[type="text"]')];
      const other = inputs.find((input) => input !== document.activeElement);
      const colour = (element: Element | null | undefined) =>
        element ? window.getComputedStyle(element).borderColor : "";
      return { focused: colour(document.activeElement), other: colour(other) };
    });
    expect(borders.focused).not.toBe(borders.other);
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Senior Android Engineer");
    await tabTo(page, /^Remote$/);
    await page.keyboard.press("Space");
    await expect(page.getByRole("checkbox", { name: "Remote" })).toBeChecked();
    await page.keyboard.press("Space");
    await expect(page.getByRole("checkbox", { name: "Remote" })).not.toBeChecked();
    await tabTo(page, /^Search jobs$/);
    const finished = page.waitForResponse(
      async (response) =>
        /\/api\/v1\/runs\/[^/]+$/.test(new URL(response.url()).pathname) &&
        ((await response.json()) as { status: string }).status === "succeeded",
      { timeout: 30_000 },
    );
    await page.keyboard.press("Enter");
    await finished;
    expect(searchStarts).toHaveLength(1);
    await expect(page.getByRole("region", { name: "Searching job sources" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Search jobs" })).toBeEnabled();
    await expect(page.getByTestId("search-summary")).toContainText(
      "Senior Android Engineer · Berlin",
    );
    await expect(page.getByTestId("listing-card").first()).toBeVisible();

    // On to the first action of the first card, and use it.
    const passed = await tabTo(page, /^Open original posting/);
    expect(passed.length).toBeGreaterThan(0);
    const inFirstCard = await page.evaluate(() => {
      const first = document.querySelector('[data-testid="listing-card"]');
      return Boolean(first && document.activeElement && first.contains(document.activeElement));
    });
    expect(inFirstCard, "the first card's first action is reached first").toBe(true);
    const [tab] = await Promise.all([page.waitForEvent("popup"), page.keyboard.press("Enter")]);
    await tab.waitForURL(/^https:\/\//);
    await tab.close();
    await expect(
      page.getByTestId("listing-card").first().getByTestId("card-feedback"),
    ).not.toBeEmpty();

    // The next actions are reachable the same way.
    await tabTo(page, /^(Save to board|Review my CV against it)/);
    problems.assertNone();
  });

  test("narrow screen (390 px): search, saved listings and sources fit", async ({
    page,
    context,
    baseURL,
  }) => {
    test.setTimeout(90_000);
    await stubOtherSites(context);
    await page.setViewportSize({ width: 390, height: 844 });
    await ensureSignedIn(page, ACCOUNT);
    const problems = watchPage(page, baseURL ?? "");
    const searchStarts = countSearchStarts(page);

    await openJobs(page);
    await expect(page.getByTestId("search-summary")).toBeVisible();
    await expect(page.getByTestId("listing-card").first()).toBeVisible();
    await expectNoSidewaysScroll(page);
    const role = groupedCard(page);
    await role.scrollIntoViewIfNeeded();
    await expect(role.getByTestId("other-sources")).toBeVisible();
    await expect(role.getByRole("button", { name: /^Open original posting/ })).toBeVisible();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/discovery-mobile.png`, fullPage: true });

    await page.getByRole("tab", { name: "Saved and imported" }).click();
    await expect(page.getByTestId("listing-card").first()).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.getByRole("button", { name: "Add a role by hand" }).click();
    const dialog = page.getByRole("dialog", { name: "Add a role by hand" });
    await expect(dialog.getByRole("textbox", { name: "Job title" })).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    await page.goto("/jobs/sources");
    await expect(page.getByTestId("source-xing")).toBeVisible();
    await expect(page.getByTestId("fixture-import")).toBeVisible();
    await expectNoSidewaysScroll(page);
    await page.screenshot({
      path: `${SCREENSHOT_DIR}/discovery-sources-mobile.png`,
      fullPage: true,
    });
    expect(searchStarts).toHaveLength(0);
    problems.assertNone();
  });
});
