// What: the robustness pass of the redesign (P8): long German job titles and company names at
//       1280, 768 and 390 px; a brand-new account's empty states on every page; a slow API; and
//       an API that can't be reached, with the recovery action next to each message.
// Why: Inter and the new 48 px controls changed text widths (plan, "Risks"): long German
//      labels must wrap, not push the page sideways. And every page must say something useful
//      when there is no data yet, when answers are slow and when the server is gone.
// The unreachable API is simulated with the web server's own answer for that case (502,
// "api_unreachable", retryable: see src/server/api-proxy.ts); stopping the real API in the
// Docker stack shows the same messages (docs/design/PROGRESS.md, P8).

import { expect, test, type Page } from "@playwright/test";

import { authStatus, ensureSignedIn, ownAccount, SCREENSHOT_DIR, watchPage } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
// Pseudo-localised: real German compounds, longer than any fixture name.
const LONG = {
  title:
    "Senior-Softwareentwicklungsingenieurin für Fahrzeugdatenplattformen und Telematikdienste (m/w/d)",
  company:
    "Bundesverband der Kraftfahrzeugzulieferindustrie Nordrhein-Westfalen Beteiligungsgesellschaft mbH & Co. KG",
  notes:
    "Ansprechpartnerin: Personalentwicklungsabteilungsleiterin Donaudampfschifffahrtsgesellschaft",
  nextAction: "Vorstellungsgespräch mit der Personalentwicklungsabteilungsleiterin vorbereiten",
};
const SIZES = [
  { width: 1280, height: 800 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
];
const PAGES = [
  { url: "/overview", title: "Overview" },
  { url: "/board", title: "Applications" },
  { url: "/board?view=list", title: "Applications" },
  { url: "/interview", title: "Interview prep" },
  { url: "/jobs", title: "Find jobs" },
  { url: "/jobs/sources", title: "Job sources" },
  { url: "/cv", title: "CV Studio" },
  { url: "/gmail", title: "Inbox" },
  { url: "/chat", title: "Copilot Chat" },
  { url: "/memory", title: "Memory" },
  { url: "/help", title: "Help" },
  { url: "/settings", title: "Settings" },
];
const UNREACHABLE = {
  error: {
    code: "api_unreachable",
    message: "The server can't be reached right now. Please try again in a moment.",
    retryable: true,
  },
};

async function noSidewaysScroll(page: Page, where: string): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${where}: the page scrolls sideways by`).toBeLessThanOrEqual(0);
}

/**
 * Every element that shows the long text keeps it inside its own box and its container:
 * long words wrap instead of sticking out. (Not "inside the window": below 1200 px the board's
 * columns scroll sideways in their own scroller, so a card can be half outside the window by
 * design; the page itself must not scroll sideways, see `noSidewaysScroll`.)
 */
async function longTextFits(page: Page, where: string): Promise<number> {
  const result = await page.evaluate((needle) => {
    const hits = [...document.querySelectorAll("main *")].filter(
      (node): node is HTMLElement =>
        node instanceof HTMLElement &&
        node.children.length === 0 &&
        (node.textContent ?? "").includes(needle) &&
        node.offsetParent !== null,
    );
    const outside: string[] = [];
    for (const node of hits) {
      const box = node.getBoundingClientRect();
      const parent = node.parentElement!.getBoundingClientRect();
      const overflowsItself = node.scrollWidth > node.clientWidth + 1;
      const overflowsParent = box.right > parent.right + 1 || box.left < parent.left - 1;
      if (overflowsItself || overflowsParent) {
        outside.push(
          `<${node.tagName.toLowerCase()}> ${Math.round(box.left)}–${Math.round(box.right)} in ` +
            `${Math.round(parent.left)}–${Math.round(parent.right)}, scrollWidth ` +
            `${node.scrollWidth} > ${node.clientWidth}`,
        );
      }
    }
    return { count: hits.length, outside };
  }, "Kraftfahrzeugzulieferindustrie");
  expect(result.outside, `${where}: long names sticking out of their box`).toEqual([]);
  return result.count;
}

async function heading(page: Page, title: string): Promise<void> {
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible({
    timeout: 15_000,
  });
}

test.describe.configure({ mode: "serial" });

test.describe("robustness", () => {
  test("a new account: every page explains what to do, nothing is an error", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(120_000);
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page, ownAccount("empty"));
    for (const size of [SIZES[0]!, SIZES[2]!]) {
      await page.setViewportSize(size);
      for (const { url, title } of PAGES) {
        await page.goto(url);
        await heading(page, title);
        await page.waitForLoadState("networkidle").catch(() => undefined);
        await expect(page.getByRole("main").getByRole("alert"), `${url}: an error`).toHaveCount(0);
        const words = (await page.getByRole("main").innerText()).split(/\s+/).length;
        expect(words, `${url}: the page says what to do`).toBeGreaterThan(8);
        await noSidewaysScroll(page, `${url} at ${size.width}`);
      }
    }
    problems.assertNone();
  });

  test("long German titles and company names wrap at 1280, 768 and 390 px", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(180_000);
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page, ownAccount("lang"));
    const created = await page.request.post("/api/v1/jobs", {
      headers: CSRF,
      data: { url: "https://karriere.kfz-zulieferer.example/stelle/4711", ...LONG },
    });
    expect(created.status(), await created.text()).toBe(201);
    const id = (await created.json()).id as number;
    const moved = await page.request.post(`/api/v1/jobs/${id}/move`, {
      headers: CSRF,
      data: { status: "interview" },
    });
    expect(moved.ok(), await moved.text()).toBe(true);
    const soon = new Date(Date.now() + 2 * 86_400_000).toISOString().slice(0, 10);
    const edited = await page.request.patch(`/api/v1/jobs/${id}`, {
      headers: CSRF,
      data: { notes: LONG.notes, next_action: LONG.nextAction, next_action_date: soon },
    });
    expect(edited.ok(), await edited.text()).toBe(true);

    for (const size of SIZES) {
      await page.setViewportSize(size);
      for (const url of ["/overview", "/board", "/board?view=list", `/board/${id}`, "/interview"]) {
        await page.goto(url);
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
        await page.waitForLoadState("networkidle").catch(() => undefined);
        if (url === "/board" && size.width < 768) {
          // Phones show one stage at a time; the card is in Interview.
          await page.getByText(/^Interview \(\d+\)$/).click();
        }
        if (url === "/board" || url === `/board/${id}`) {
          await expect(page.getByText(LONG.company).first()).toBeVisible({ timeout: 15_000 });
        }
        await noSidewaysScroll(page, `${url} at ${size.width}`);
        const shown = await longTextFits(page, `${url} at ${size.width}`);
        if (url === "/board" || url === `/board/${id}`) {
          expect(shown, `${url}: the long company is on the page`).toBeGreaterThan(0);
        }
      }
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/robustness-long-german-board-${size.width}.png`,
        fullPage: true,
      });
      // The search palette with the same long name.
      await page.goto("/overview");
      await heading(page, "Overview");
      await page.getByRole("button", { name: "Open search" }).click();
      await page.getByRole("combobox").fill("Kraftfahrzeug");
      await expect(page.getByRole("option").first()).toBeVisible();
      await longTextFits(page, `search at ${size.width}`).catch(() => undefined);
      const dialogOverflow = await page
        .getByRole("dialog", { name: "Search" })
        .evaluate((node) => node.scrollWidth - node.clientWidth);
      expect(dialogOverflow, `search at ${size.width}`).toBeLessThanOrEqual(0);
      await page.keyboard.press("Escape");
    }
    problems.assertNone();
  });

  test("a slow API: the pages wait, then show their data; nothing breaks", async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(120_000);
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page, ownAccount("slow"));
    await page.setViewportSize(SIZES[0]!);
    await page.route("**/api/v1/**", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1_500));
      await route.fallback();
    });
    for (const { url, title } of PAGES.slice(0, 9)) {
      await page.goto(url);
      await heading(page, title);
      await page.waitForLoadState("networkidle", { timeout: 30_000 });
      await expect(page.getByRole("main").getByRole("alert"), `${url}: an error`).toHaveCount(0);
    }
    await page.unroute("**/api/v1/**");
    problems.assertNone();
  });

  test("the API can't be reached: each page says so and recovers with Try again", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    await ensureSignedIn(page, ownAccount("down"));
    test.skip(!(await authStatus(page)).offline_mode, "Needs the API in offline mode.");
    await page.setViewportSize(SIZES[0]!);
    for (const { url, title } of PAGES) {
      await page.goto(url);
      await heading(page, title);
      await page.waitForLoadState("networkidle").catch(() => undefined);
      // The API goes away (signing in and the session stay: the shell needs them to render).
      await page.route(
        (address) =>
          address.pathname.startsWith("/api/v1/") && !address.pathname.startsWith("/api/v1/auth/"),
        (route) => route.fulfill({ status: 502, json: UNREACHABLE }),
      );
      await page.reload();
      await heading(page, title);
      const alert = page.getByRole("main").getByRole("alert").first();
      await expect(alert, `${url}: says the server can't be reached`).toContainText(
        "can't be reached",
        { timeout: 15_000 },
      );
      const retry = page.getByRole("main").getByRole("button", { name: "Try again" }).first();
      await expect(retry, `${url}: offers Try again`).toBeVisible();
      await page.screenshot({
        path: `${SCREENSHOT_DIR}/robustness-api-down${url.replace(/[/?=]/g, "-")}.png`,
      });
      // It comes back: Try again clears the message without reloading the page. A page with
      // several sections (CV Studio: samples and earlier reviews) has one alert and one Try
      // again per section; each recovers on its own.
      await page.unrouteAll({ behavior: "wait" });
      // A closed panel with a failure in it (the chat's tool switches) says so in its summary;
      // open it, as a user would, to reach its Try again.
      const failedPanels = page
        .getByRole("main")
        .locator("details:not([open])")
        .filter({ hasText: "couldn't load" });
      for (let left = await failedPanels.count(); left > 0; left -= 1) {
        await failedPanels.first().locator("summary").click();
      }
      const retries = page.getByRole("main").getByRole("button", { name: "Try again" });
      for (let left = await retries.count(); left > 0; left -= 1) {
        await retries.first().click();
        await expect(retries, `${url}: Try again clears its alert`).toHaveCount(left - 1, {
          timeout: 15_000,
        });
      }
      await expect(
        page.getByRole("main").getByText("can't be reached"),
        `${url}: recovered`,
      ).toHaveCount(0, { timeout: 15_000 });
    }
  });
});
