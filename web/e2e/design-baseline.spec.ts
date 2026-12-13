// What: full-page screenshots of every route of the app, at several window sizes, in the light
//       and the dark colour scheme, for the redesign's before/after comparison (docs/design/).
// Why: each redesign phase must be measured against how the app looked before it. These are
//      plain screenshots for people to compare, not `toHaveScreenshot` assertions (those come
//      in phase P8). Console errors and failed requests seen on the way are written next to
//      the screenshots, so a broken page is visible in the baseline too.
// Run: `sh scripts/design_baseline.sh` from the repository root: it starts an offline stack
//      on a fresh data folder, loads the mockup fixture (app/offline/seed_mockup.py) and runs
//      this file. Tagged @design-baseline: playwright.config.ts leaves it out of `npm run e2e`
//      unless DESIGN_BASELINE=1.
//        DESIGN_SHOTS_DIR  where to write   (default ../docs/design/baseline, from web/)
//        DESIGN_SIZES      e.g. "1585x992,1280x800,768x1024,390x844" (default: the P0 three)
//        DESIGN_EMAIL / DESIGN_PASSWORD   the seeded account
//        DESIGN_ROUTES     only these routes, by name, e.g. "board,board-job" (default: all)
//        DESIGN_DEV_URL    a `next dev` server, for /dev/components (404 in production builds)

import fs from "node:fs";
import path from "node:path";

import { expect, test, type Browser, type Page } from "@playwright/test";

const env = process.env;
const OUT_DIR = path.resolve(env.DESIGN_SHOTS_DIR ?? "../docs/design/baseline");
const EMAIL = env.DESIGN_EMAIL ?? "mockup@example.com";
const PASSWORD = env.DESIGN_PASSWORD ?? "correct horse battery staple";
const DEV_URL = env.DESIGN_DEV_URL?.replace(/\/+$/, "");
const SIZES = (env.DESIGN_SIZES ?? "1585x992,1280x800,390x844").split(",").map((size) => {
  const [width = NaN, height = NaN] = size.trim().split("x").map(Number);
  if (!(width > 0 && height > 0)) throw new Error(`DESIGN_SIZES: "${size}" is not WIDTHxHEIGHT`);
  return { width, height, label: `${width}x${height}` };
});
const SCHEMES = ["light", "dark"] as const;

interface Route {
  name: string; // file name part, e.g. "board-job"
  path: string | ((ids: Ids) => string);
  signedIn: boolean;
}

interface Ids {
  jobId: number;
  documentId: number;
  threadId: string;
}

// Every web/src/app/**/page.tsx. "/" only redirects (to /board), but it is a route too.
const ROUTES: Route[] = [
  { name: "login", path: "/login", signedIn: false },
  { name: "register", path: "/register", signedIn: false },
  { name: "root", path: "/", signedIn: true },
  { name: "welcome", path: "/welcome", signedIn: true },
  { name: "board", path: "/board", signedIn: true },
  { name: "board-list", path: "/board?view=list", signedIn: true },
  { name: "board-job", path: (ids) => `/board/${ids.jobId}`, signedIn: true },
  { name: "board-job-interview", path: (ids) => `/board/${ids.jobId}/interview`, signedIn: true },
  { name: "jobs", path: "/jobs", signedIn: true },
  { name: "jobs-sources", path: "/jobs/sources", signedIn: true },
  { name: "cv", path: "/cv", signedIn: true },
  { name: "cv-document", path: (ids) => `/cv/${ids.documentId}`, signedIn: true },
  { name: "gmail", path: "/gmail", signedIn: true },
  { name: "chat", path: "/chat", signedIn: true },
  // The same route with a saved chat open (the salary estimate, as in the chat mockup).
  { name: "chat-thread", path: (ids) => `/chat?thread=${ids.threadId}`, signedIn: true },
  { name: "memory", path: "/memory", signedIn: true },
  { name: "help", path: "/help", signedIn: true },
  { name: "settings", path: "/settings", signedIn: true },
];

const ONLY = env.DESIGN_ROUTES?.split(",").map((name) => name.trim());
const SELECTED = ROUTES.filter((route) => !ONLY || ONLY.includes(route.name));
const problems: string[] = [];

function watch(page: Page, label: string) {
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    // A 401 from GET /auth/me is how the app learns that nobody is signed in (see helpers.ts).
    if (/Failed to load resource.*\b401\b/.test(message.text())) return;
    problems.push(`${label}: console error: ${message.text()}`);
  });
  page.on("pageerror", (error) => problems.push(`${label}: page error: ${error.message}`));
  page.on("response", (response) => {
    if (response.status() >= 500) problems.push(`${label}: ${response.status()} ${response.url()}`);
  });
}

/** Waits until the page has drawn its data: no requests for a moment, fonts loaded. */
async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => undefined);
  await page
    .getByRole("heading", { level: 1 })
    .first()
    .waitFor({ timeout: 5_000 })
    .catch(() => undefined);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
}

async function shoot(page: Page, name: string, scheme: string, size: string): Promise<void> {
  await settle(page);
  // Pages that scroll on load (an open chat) would otherwise be captured with a shifted header
  // and the focused skip link showing.
  await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur();
    window.scrollTo(0, 0);
  });
  await page.screenshot({
    path: path.join(OUT_DIR, `${name}--${size}--${scheme}.png`),
    fullPage: true,
    animations: "disabled",
    caret: "hide",
  });
}

async function newPage(browser: Browser, scheme: (typeof SCHEMES)[number], baseURL?: string) {
  const context = await browser.newContext({ baseURL, colorScheme: scheme, viewport: SIZES[0] });
  return context.newPage();
}

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByRole("textbox", { name: "Email" }).fill(EMAIL);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

async function lookUpIds(page: Page): Promise<Ids> {
  const jobs = (await (await page.request.get("/api/v1/jobs")).json()) as {
    id: number;
    company: string;
    status: string;
  }[];
  // The card the mockup mailbox moved to Interview: it has a history and Gmail evidence.
  const job =
    jobs.find((j) => j.company.startsWith("Nordlicht Mobility")) ??
    jobs.find((j) => j.status === "interview") ??
    jobs[0];
  const documents = (await (await page.request.get("/api/v1/ats/documents")).json()) as {
    id: number;
  }[];
  const threads = (await (await page.request.get("/api/v1/chat/threads")).json()) as {
    id: string;
    title: string;
  }[];
  const thread = threads.find((t) => t.title.startsWith("What salary")) ?? threads[0];
  const document = documents[0];
  if (!job || !document || !thread) {
    throw new Error("The mockup fixture is not loaded: run sh scripts/design_baseline.sh");
  }
  return { jobId: job.id, documentId: document.id, threadId: thread.id };
}

test.describe("design baseline @design-baseline", () => {
  test.skip(!env.DESIGN_BASELINE, "Runs only with DESIGN_BASELINE=1 (scripts/design_baseline.sh).");
  test.describe.configure({ mode: "serial" });

  test.beforeAll(() => {
    fs.mkdirSync(OUT_DIR, { recursive: true });
  });

  test.afterAll(() => {
    const report = problems.length ? problems.join("\n") : "none";
    fs.writeFileSync(path.join(OUT_DIR, "_problems.txt"), `${report}\n`);
  });

  for (const scheme of SCHEMES) {
    test(`every route in ${scheme}`, async ({ browser, baseURL }) => {
      test.setTimeout(600_000);
      const signedOut = await newPage(browser, scheme, baseURL);
      const page = await newPage(browser, scheme, baseURL);
      await signIn(page);
      const ids = await lookUpIds(page);
      for (const size of SIZES) {
        for (const route of SELECTED) {
          const target = route.signedIn ? page : signedOut;
          const label = `${route.name} ${size.label} ${scheme}`;
          await target.setViewportSize(size);
          target.removeAllListeners("console");
          target.removeAllListeners("pageerror");
          target.removeAllListeners("response");
          watch(target, label);
          const url = typeof route.path === "string" ? route.path : route.path(ids);
          await target.goto(url);
          await shoot(target, route.name, scheme, size.label);
        }
      }
      await page.context().close();
      await signedOut.context().close();
    });
  }

  test("the component gallery (dev server only)", async ({ browser }) => {
    test.skip(!DEV_URL, "Needs DESIGN_DEV_URL: /dev/components answers 404 in production builds.");
    test.skip(Boolean(ONLY && !ONLY.includes("dev-components")), "Not in DESIGN_ROUTES.");
    test.setTimeout(300_000);
    for (const scheme of SCHEMES) {
      const page = await newPage(browser, scheme, DEV_URL);
      for (const size of SIZES) {
        const label = `dev-components ${size.label} ${scheme}`;
        await page.setViewportSize(size);
        page.removeAllListeners("console");
        page.removeAllListeners("pageerror");
        page.removeAllListeners("response");
        watch(page, label);
        await page.goto("/dev/components");
        await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({
          timeout: 60_000,
        });
        await shoot(page, "dev-components", scheme, size.label);
      }
      await page.context().close();
    }
  });
});
