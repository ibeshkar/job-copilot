// Global search (⌘K / Ctrl+K) and the notification bell in a real browser: roles and names a
// screen reader uses, the whole flow with the keyboard only, the results linking to the right
// pages, and a second account never seeing the first one's data.

import { expect, test, type Page } from "@playwright/test";

import { authStatus, ensureSignedIn, watchPage, E2E_PASSWORD } from "./helpers";

const HEADERS = { "X-Requested-With": "jobcopilot" };
const SEARCH_FIELD = "Search applications, jobs, companies, chats and CV files";

/** A card only this run has: an accented company, so "zephyr" must find "Zéphyr". */
async function addProbeJob(page: Page): Promise<{ id: number; title: string; company: string }> {
  const stamp = Date.now().toString(36);
  const title = `Spotlight Probe Engineer ${stamp}`;
  const company = `Zéphyr Probe Labs ${stamp}`;
  const response = await page.request.post("/api/v1/jobs", {
    headers: HEADERS,
    data: { url: `https://jobs.zephyr.example/${stamp}`, title, company },
  });
  expect(response.status(), await response.text()).toBe(201);
  return { id: (await response.json()).id as number, title, company };
}

async function openPalette(page: Page) {
  await page.keyboard.press("ControlOrMeta+k");
  const dialog = page.getByRole("dialog", { name: "Search" });
  await expect(dialog).toBeVisible();
  const field = dialog.getByRole("combobox", { name: SEARCH_FIELD });
  await expect(field).toBeFocused();
  return { dialog, field };
}

test.describe("global search and notifications (1280x800)", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("search is a keyboard-operable combobox whose results open the right page", async ({
    page,
    baseURL,
  }) => {
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page);
    const job = await addProbeJob(page);
    await page.goto("/overview");
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();

    // The header button: its name contains its visible text, and it names the shortcut.
    const button = page.getByRole("button", { name: "Open search" });
    await expect(button).toHaveAttribute("aria-keyshortcuts", "Meta+K Control+K");

    // Ctrl+K / ⌘K opens it with the field focused and the quick actions listed.
    const { dialog, field } = await openPalette(page);
    const list = dialog.getByRole("listbox", { name: "Search results and actions" });
    await expect(field).toHaveAttribute("aria-controls", (await list.getAttribute("id"))!);
    await expect(list.getByRole("group", { name: "Actions" }).getByRole("option")).toHaveText([
      /^Add job/,
      /^Upload CV/,
      /^Sync Gmail/,
      /^New chat/,
      /^Find jobs/,
    ]);

    // Accents and case don't matter; results are grouped; the first one is active.
    await page.keyboard.type("ZEPHYR probe");
    const applications = list.getByRole("group", { name: "Applications" });
    await expect(applications.getByRole("option", { name: new RegExp(job.title) })).toBeVisible();
    await expect(list.getByRole("group", { name: "Companies" })).toContainText(job.company);
    await expect(dialog.getByRole("status")).toHaveText(/^\d+ results?$/);
    const active = await field.getAttribute("aria-activedescendant");
    expect(active).toBeTruthy();
    await expect(page.locator(`#${active}`)).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(`#${active}`)).toHaveAttribute("role", "option");
    // The active row is the app's selected fill with dark text, not white on blue.
    const colours = await page
      .locator(`#${active}`)
      .evaluate((el) => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]);
    expect(colours[0]).not.toBe("rgb(255, 255, 255)");
    expect(colours[1]).toBe("rgb(236, 242, 254)"); // tokens.ts light `selected` #ECF2FE

    // ↓ moves the active option; ↑ comes back; Enter opens the job.
    await page.keyboard.press("ArrowDown");
    await expect(field).not.toHaveAttribute("aria-activedescendant", active!);
    await page.keyboard.press("ArrowUp");
    await expect(field).toHaveAttribute("aria-activedescendant", active!);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/board/${job.id}$`));
    await expect(dialog).toBeHidden();

    // A company opens the board filtered to it.
    await openPalette(page);
    await page.keyboard.type("zephyr probe labs");
    const company = page
      .getByRole("group", { name: "Companies" })
      .getByRole("option", { name: new RegExp(job.company) });
    await expect(company).toBeVisible();
    await company.click();
    await expect(page.getByRole("dialog", { name: "Search" })).toBeHidden();
    await expect(page).toHaveURL(/\/board$/);
    await expect(page.getByRole("link", { name: job.title })).toBeVisible();

    // A quick action by keyboard; Escape closes and nothing is opened.
    await openPalette(page);
    await page.keyboard.type("find jobs");
    await expect(page.getByRole("option", { name: /^Find jobs/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await page.keyboard.press("Enter");
    await expect(page.getByRole("dialog", { name: "Search" })).toBeHidden();
    await expect(page).toHaveURL(/\/jobs$/);
    // ⌘K also works while a text field has focus.
    await page.locator("main input").first().focus();
    await openPalette(page);
    await page.keyboard.type("no such thing qqq");
    await expect(page.getByTestId("global-search-empty")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Search" })).toBeHidden();
    await expect(page).toHaveURL(/\/jobs$/);

    problems.assertNone();
  });

  test("the bell names its unread count, opens with the keyboard and marks items seen", async ({
    page,
    baseURL,
  }) => {
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page);
    await page.goto("/overview");
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();

    const bell = page.getByTestId("header-notifications");
    await expect(bell).toHaveAccessibleName(/^Notifications(, \d+ unread)?$/);
    await expect(bell).toHaveAttribute("aria-haspopup", "dialog");
    await bell.focus();
    await page.keyboard.press("Enter");
    const panel = page.getByRole("dialog", { name: "Notifications" });
    await expect(panel).toBeVisible();
    await expect(bell).toHaveAttribute("aria-expanded", "true");
    // Focus moves into the panel and Tab stays inside it.
    await expect.poll(() => panel.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    await page.keyboard.press("Tab");
    await expect.poll(() => panel.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    // Opening it marked everything as seen.
    await expect(bell).toHaveAccessibleName("Notifications");
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(bell).toBeFocused();

    // "View all" leads to Overview → Recent changes.
    await bell.click();
    await page
      .getByRole("dialog", { name: "Notifications" })
      .getByRole("link", { name: "View all" })
      .click();
    await expect(page).toHaveURL(/\/overview#recent$/);
    await expect(page.getByRole("heading", { level: 2, name: "Recent changes" })).toBeVisible();

    problems.assertNone();
  });

  test("a second account never sees the first one's search results or notifications", async ({
    page,
    browser,
    baseURL,
  }) => {
    const status = await authStatus(page);
    test.skip(!status.registration_open, "needs open registration for a second account");
    await ensureSignedIn(page);
    const job = await addProbeJob(page);

    const other = await browser.newContext({ baseURL });
    const second = await other.newPage();
    const email = `p7-other-${Date.now().toString(36)}@example.com`;
    const created = await second.request.post("/api/v1/auth/register", {
      headers: HEADERS,
      data: { display_name: "Other Person", email, password: E2E_PASSWORD },
    });
    expect(created.ok(), await created.text()).toBe(true);
    // Registering signs this browser context in.
    await second.goto("/overview");

    const results = await second.request.get(`/api/v1/search?q=${encodeURIComponent(job.company)}`);
    expect(await results.json()).toMatchObject({ groups: [] });
    await expect(second.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    await second.getByRole("button", { name: "Open search" }).click();
    await second.getByRole("combobox", { name: SEARCH_FIELD }).fill(job.title);
    await expect(second.getByTestId("global-search-empty")).toBeVisible();
    const feed = await (await second.request.get("/api/v1/notifications")).json();
    expect(feed).toMatchObject({ items: [], unread_count: 0 });
    await expect(second.getByTestId("header-notifications")).toHaveAccessibleName("Notifications");
    await other.close();
  });
});
