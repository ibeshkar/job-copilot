// What: visual regression tests: `toHaveScreenshot` of every route and of /dev/components at
//       1280 × 800 and 390 × 844, light and dark, with the mockup fixture's data. The
//       baselines are committed in e2e/visual-baselines/.
// Why: the redesign is done; a later change to a token, a theme default or a shared component
//      must show its effect on every page as a failing diff, not by chance. Fonts and their
//      rendering differ between macOS and Linux, so the baselines are made and checked only
//      inside the Playwright Docker image (scripts/visual_baselines.sh), against the Docker
//      Compose offline stack with a freshly seeded mockup fixture.
// Run: sh scripts/visual_baselines.sh                     # compare with the baselines
//      sh scripts/visual_baselines.sh --update-snapshots  # accept the new look
//      Tagged @visual: playwright.config.ts leaves it out of `npm run e2e` unless VISUAL=1.
//        VISUAL_EMAIL / VISUAL_PASSWORD  the seeded account
//        VISUAL_DEV_URL    a `next dev` server, for /dev/components (404 in production builds)
//        VISUAL_ROUTES     only these routes, by name, e.g. "board,overview"
// Clock: the fixture is seeded on a frozen clock, VISUAL_NOW (09:00 UTC on the day of the run,
// set by the script), and every page's clock is pinned 15 minutes later, when the seed is
// done. So the data's order and every "today", "yesterday" or "3 hours ago" are the same at
// any hour of the run.
// Volatile text: dates and weekdays still depend on the day of the run. They, clock times and
// "… ago" are replaced by fixed placeholders ("[date]", "[time]", "[ago]") before each
// capture, so a page's layout stays comparable from day to day. Nothing the test changes is
// sent back to the app.

import {
  expect,
  test,
  type Browser,
  type BrowserContext,
  type BrowserContextOptions,
  type Page,
} from "@playwright/test";

import { lookUpIds, ROUTES, signInAs, type Ids } from "./screens";

const env = process.env;
const EMAIL = env.VISUAL_EMAIL ?? "mockup@example.com";
const PASSWORD = env.VISUAL_PASSWORD ?? "correct horse battery staple";
const DEV_URL = env.VISUAL_DEV_URL?.replace(/\/+$/, "");
/** The browser's frozen clock: 15 minutes after the seed's (see "Clock" above). */
const PAGE_NOW = env.VISUAL_NOW ? Date.parse(env.VISUAL_NOW) + 15 * 60_000 : undefined;
const SIZES = [
  { width: 1280, height: 800, label: "1280" },
  { width: 390, height: 844, label: "390" },
];
const SCHEMES = ["light", "dark"] as const;
type Scheme = (typeof SCHEMES)[number];

// The notification bell is left out: opening it marks the items seen, so the next capture
// would differ from the first. The answer-card states exist only at 1585 px.
const SKIPPED = new Set(["overview-notifications", "chat-thread-card", "chat-thread-card-company"]);
// Empty means all (the Docker script always passes the variable on).
const ONLY = env.VISUAL_ROUTES
  ? env.VISUAL_ROUTES.split(",").map((name) => name.trim())
  : undefined;
const SELECTED = ROUTES.filter(
  (route) => !SKIPPED.has(route.name) && (!ONLY || ONLY.includes(route.name)),
);

/** Replaces text that depends on the day of the run with fixed placeholders, now and in
 *  everything the page draws later (a list that re-renders, a "just now" that ticks). */
async function freezeVolatileText(page: Page): Promise<void> {
  await page.evaluate(() => {
    const MONTH = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\\.?";
    const DAY = "(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?:day|sday|nesday|rsday|urday)?\\b\\.?,?";
    const UNIT =
      "(?:s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?|w|weeks?|mo|months?|y|years?)";
    const RULES: [RegExp, string][] = [
      [new RegExp(`\\b(?:${DAY}\\s)?\\d{1,2}\\s${MONTH}(?:\\s\\d{4})?`, "g"), "[date]"],
      [new RegExp(`\\b(?:${DAY}\\s)?${MONTH}\\s\\d{1,2}(?:,\\s\\d{4})?`, "g"), "[date]"],
      [/\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b/g, "[date]"],
      [/\b\d{1,2}\/\d{1,2}\/\d{2,4}\b/g, "[date]"],
      [new RegExp(`\\b${DAY}(?=\\s|$)`, "g"), "[day]"],
      [/\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]m)?\b/gi, "[time]"],
      [new RegExp(`\\b(?:about\\s)?\\d+\\s?${UNIT}\\.?\\sago\\b`, "gi"), "[ago]"],
      [new RegExp(`\\bin\\s\\d+\\s${UNIT}\\b`, "gi"), "[ago]"],
      [/\bjust now\b/gi, "[ago]"],
    ];
    const skip = new Set(["SCRIPT", "STYLE", "TEXTAREA"]);
    const fix = (node: Node) => {
      if (skip.has(node.parentElement?.tagName ?? "")) return;
      let text = node.nodeValue ?? "";
      for (const [pattern, placeholder] of RULES) text = text.replace(pattern, placeholder);
      if (text !== node.nodeValue) node.nodeValue = text; // placeholders match no rule: no loop
    };
    const fixAll = (root: Node) => {
      if (root.nodeType === Node.TEXT_NODE) return fix(root);
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) fix(node);
    };
    fixAll(document.body);
    new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        if (mutation.type === "characterData") fix(mutation.target);
        mutation.addedNodes.forEach(fixAll);
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
  });
}

/** Waits until the page has drawn its data: no requests for a moment, fonts loaded. */
async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => undefined);
  await page
    .getByRole("heading", { level: 1 })
    .first()
    .waitFor({ timeout: 10_000 })
    .catch(() => undefined);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400);
}

async function capture(page: Page, name: string, overlay?: string): Promise<void> {
  await settle(page);
  await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur();
    window.scrollTo(0, 0);
  });
  await freezeVolatileText(page);
  if (overlay === "search") {
    await page.getByRole("button", { name: "Open search" }).click();
    await page.getByRole("combobox").fill("nord");
    await page.getByRole("option").nth(1).waitFor({ timeout: 10_000 });
    await settle(page);
  } else if (overlay === "saved-searches") {
    await page.getByRole("button", { name: /^Saved searches/ }).click();
    await page.getByRole("dialog", { name: "Saved searches" }).waitFor({ timeout: 10_000 });
    await settle(page);
  }
  await page.waitForTimeout(200);
  await expect(page).toHaveScreenshot(`${name}.png`, { fullPage: true });
}

/**
 * P9: opening a saved search marks its jobs as seen on the server, so the first capture of
 * Find jobs would empty the "New" state for every later one. Captures answer that call here,
 * so each one shows the seeded state (some jobs New).
 */
async function keepNewJobsNew(context: BrowserContext): Promise<void> {
  await context.route("**/api/v1/discovery/searches/*/viewed", (route) =>
    route.fulfill({ status: 200, json: { search_id: 0, last_viewed_at: null } }),
  );
}

async function newPage(
  browser: Browser,
  scheme: Scheme,
  size: (typeof SIZES)[number],
  baseURL: string | undefined,
  storageState?: BrowserContextOptions["storageState"],
): Promise<Page> {
  const context = await browser.newContext({
    baseURL,
    colorScheme: scheme,
    viewport: { width: size.width, height: size.height },
    storageState,
    reducedMotion: "reduce",
    // As in playwright.config.ts (contexts made by hand don't inherit `use`).
    locale: "en-GB",
    timezoneId: "Europe/Berlin",
  });
  if (PAGE_NOW !== undefined) await context.clock.setFixedTime(PAGE_NOW);
  await keepNewJobsNew(context);
  return context.newPage();
}

test.describe("visual regression @visual", () => {
  test.skip(!env.VISUAL, "Runs only with VISUAL=1 (scripts/visual_baselines.sh).");
  test.skip(
    process.platform !== "linux",
    "Baselines are made in the Playwright Docker image: run sh scripts/visual_baselines.sh.",
  );
  test.describe.configure({ mode: "serial" });
  test.skip(
    PAGE_NOW === undefined || Number.isNaN(PAGE_NOW),
    "Needs VISUAL_NOW, the seed's frozen clock (scripts/visual_baselines.sh sets it).",
  );

  let ids: Ids;
  let signedIn: BrowserContextOptions["storageState"];

  test.beforeAll(async ({ browser, baseURL }) => {
    const context = await browser.newContext({ baseURL, locale: "en-GB" });
    const page = await context.newPage();
    await signInAs(page, EMAIL, PASSWORD);
    ids = await lookUpIds(page);
    signedIn = await context.storageState();
    await context.close();
  });

  for (const scheme of SCHEMES) {
    for (const size of SIZES) {
      for (const route of SELECTED) {
        if (route.sizes) continue;
        const name = `${route.name}--${size.label}--${scheme}`;
        test(name, async ({ browser, baseURL }) => {
          const page = await newPage(
            browser,
            scheme,
            size,
            baseURL,
            route.signedIn ? signedIn : undefined,
          );
          await page.goto(typeof route.path === "string" ? route.path : route.path(ids));
          await capture(page, name, route.overlay);
          await page.context().close();
        });
      }

      test(`dev-components--${size.label}--${scheme}`, async ({ browser }) => {
        test.skip(!DEV_URL, "Needs VISUAL_DEV_URL: /dev/components is 404 in production builds.");
        test.skip(Boolean(ONLY && !ONLY.includes("dev-components")), "Not in VISUAL_ROUTES.");
        test.setTimeout(120_000);
        const page = await newPage(browser, scheme, size, DEV_URL);
        await page.goto("/dev/components");
        // Next's dev-mode badge shows build activity; it is not part of the app.
        await page.addStyleTag({ content: "nextjs-portal { display: none; }" });
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({
          timeout: 90_000,
        });
        await capture(page, `dev-components--${size.label}--${scheme}`);
        await page.context().close();
      });
    }
  }
});
