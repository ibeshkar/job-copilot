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
//        DESIGN_LOGOS=1    company logos on: the API answers "not offline", every request to
//                          img.logo.dev gets a local stand-in picture (nothing leaves the
//                          machine; the fixture's employers are made up and have no logos),
//                          the board's cards get a domain through PATCH /jobs (in the run's
//                          throwaway data folder) and Find jobs' listings one in the answer.
//                          The web server needs a NEXT_PUBLIC_LOGO_DEV_KEY (the script sets a
//                          placeholder).

import fs from "node:fs";
import path from "node:path";

import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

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
  /** Only at these sizes ("1585x992"); default: every size in DESIGN_SIZES. */
  sizes?: string[];
  /** A test id to scroll to the top of its pane before the capture (e.g. an answer card). */
  scrollTo?: string;
  /** Opens a header overlay before the capture (P7: the search palette, the bell). */
  overlay?: "search" | "notifications";
}

interface Ids {
  jobId: number;
  documentId: number;
  threadId: string;
  /** The saved chat with the company research card. */
  companyThreadId: string;
  /** The Inbox update of the interview invitation that moved a card (as in the mockup). */
  updateId: string;
}

// Every web/src/app/**/page.tsx. "/" only redirects (to /overview since P6), but it is a route too.
const ROUTES: Route[] = [
  { name: "login", path: "/login", signedIn: false },
  { name: "register", path: "/register", signedIn: false },
  { name: "root", path: "/", signedIn: true },
  { name: "welcome", path: "/welcome", signedIn: true },
  { name: "overview", path: "/overview", signedIn: true },
  { name: "board", path: "/board", signedIn: true },
  { name: "board-list", path: "/board?view=list", signedIn: true },
  { name: "board-job", path: (ids) => `/board/${ids.jobId}`, signedIn: true },
  { name: "board-job-interview", path: (ids) => `/board/${ids.jobId}/interview`, signedIn: true },
  { name: "interview", path: "/interview", signedIn: true },
  { name: "jobs", path: "/jobs", signedIn: true },
  { name: "jobs-sources", path: "/jobs/sources", signedIn: true },
  { name: "cv", path: "/cv", signedIn: true },
  { name: "cv-document", path: (ids) => `/cv/${ids.documentId}`, signedIn: true },
  { name: "cv-tailor", path: (ids) => `/cv/${ids.documentId}?tab=tailor`, signedIn: true },
  { name: "cv-versions", path: (ids) => `/cv/${ids.documentId}?tab=versions`, signedIn: true },
  { name: "gmail", path: "/gmail", signedIn: true },
  { name: "gmail-update", path: (ids) => `/gmail?update=${ids.updateId}`, signedIn: true },
  { name: "gmail-review", path: "/gmail?tab=review", signedIn: true },
  { name: "gmail-alerts", path: "/gmail?tab=alerts", signedIn: true },
  { name: "gmail-settings", path: "/gmail?view=settings", signedIn: true },
  { name: "chat", path: "/chat", signedIn: true },
  // The same route with a saved chat open (the salary estimate, as in the chat mockup).
  { name: "chat-thread", path: (ids) => `/chat?thread=${ids.threadId}`, signedIn: true },
  // The same chats scrolled to their answer cards (the salary card, the company card).
  {
    name: "chat-thread-card",
    path: (ids) => `/chat?thread=${ids.threadId}`,
    signedIn: true,
    sizes: ["1585x992"],
    scrollTo: "salary-card",
  },
  {
    name: "chat-thread-card-company",
    path: (ids) => `/chat?thread=${ids.companyThreadId}`,
    signedIn: true,
    sizes: ["1585x992"],
    scrollTo: "company-card",
  },
  // The header's search palette with a query, and the notification bell open (P7).
  { name: "overview-search", path: "/overview", signedIn: true, overlay: "search" },
  {
    name: "overview-notifications",
    path: "/overview",
    signedIn: true,
    overlay: "notifications",
  },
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

async function shoot(
  page: Page,
  name: string,
  scheme: string,
  size: string,
  scrollTo?: string,
  overlay?: Route["overlay"],
): Promise<void> {
  await settle(page);
  // Logos load lazily: scroll through the page once so the ones below the fold are drawn.
  if (env.DESIGN_LOGOS) {
    await page.evaluate(async () => {
      for (let y = 0; y < document.body.scrollHeight; y += window.innerHeight) {
        window.scrollTo(0, y);
        await new Promise((resolve) => setTimeout(resolve, 60));
      }
    });
    await settle(page);
  }
  // Pages that scroll on load (an open chat) would otherwise be captured with a shifted header
  // and the focused skip link showing.
  await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur();
    window.scrollTo(0, 0);
  });
  if (scrollTo) {
    // Inside its own pane (the conversation scrolls, not the page), a little below the top.
    const target = page.getByTestId(scrollTo).first();
    await target.waitFor({ timeout: 10_000 });
    await target.evaluate((element) => {
      element.scrollIntoView({ block: "start" });
      let pane = element.parentElement;
      while (pane && pane.scrollHeight <= pane.clientHeight) pane = pane.parentElement;
      if (pane && pane !== document.documentElement) pane.scrollTop -= 48;
      window.scrollTo(0, 0);
    });
    await page.waitForTimeout(150);
  }
  if (overlay === "search") {
    await page.getByRole("button", { name: "Open search" }).click();
    await page.getByRole("combobox").fill("nord");
    await page.getByRole("option").nth(1).waitFor({ timeout: 10_000 });
    await settle(page);
  } else if (overlay === "notifications") {
    await page.getByTestId("header-notifications").click();
    await page.getByRole("dialog", { name: "Notifications" }).waitFor({ timeout: 10_000 });
    await settle(page);
  }
  await page.screenshot({
    path: path.join(OUT_DIR, `${name}--${size}--${scheme}.png`),
    fullPage: true,
    animations: "disabled",
    caret: "hide",
  });
}

async function newPage(browser: Browser, scheme: (typeof SCHEMES)[number], baseURL?: string) {
  const context = await browser.newContext({ baseURL, colorScheme: scheme, viewport: SIZES[0] });
  if (env.DESIGN_LOGOS) await serveStandInLogos(context);
  return context.newPage();
}

// ---------------------------------------------------------------- DESIGN_LOGOS=1

const TINTS = ["#1F6FEB", "#0E7C66", "#B5470B", "#7A3FD1", "#B42359", "#2F5D8A", "#8A6D00"];

/** A made-up mark for a made-up employer: a coloured shape and the domain's first letter. */
function standInLogo(domain: string): string {
  let hash = 0;
  for (const char of domain) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  const tint = TINTS[hash % TINTS.length];
  const letter = (domain[0] ?? "?").toUpperCase();
  const shape =
    hash % 2 === 0
      ? `<circle cx="32" cy="32" r="24" fill="${tint}"/>`
      : `<path d="M32 6 58 52H6Z" fill="${tint}"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">${shape}<text x="32" y="${hash % 2 === 0 ? 41 : 47}" font-family="Arial" font-size="24" font-weight="700" fill="#fff" text-anchor="middle">${letter}</text></svg>`;
}

/** "careers.wellenreiter-mode.example" -> "wellenreiter-mode.de" (stand-in only). */
function standInDomain(url: string | null | undefined): string | null {
  if (!url) return null;
  const labels = new URL(url).hostname.split(".");
  const name = labels.at(-2);
  return name && name !== "arbeitnow" ? `${name}.de` : null;
}

function slugDomain(company: string): string {
  const word = company
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9 ]/g, "")
    .split(" ")
    .filter(Boolean)[0];
  return `${word ?? "employer"}.de`;
}

async function serveStandInLogos(context: BrowserContext): Promise<void> {
  await context.route("**/api/v1/auth/status", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), offline_mode: false } });
  });
  // Find jobs: saved listings (`items`) and a search's page (`results[].listing`).
  await context.route(
    (url) =>
      url.pathname === "/api/v1/discovery/listings" ||
      /^\/api\/v1\/discovery\/searches\/[^/]+$/.test(url.pathname),
    async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as {
        items?: { company: string | null }[];
        results?: { listing: { company: string | null } }[];
      };
      const listings = [...(body.items ?? []), ...(body.results ?? []).map((r) => r.listing)];
      for (const listing of listings) {
        Object.assign(listing, {
          company_domain: listing.company ? slugDomain(listing.company) : null,
        });
      }
      await route.fulfill({ response, json: body });
    },
  );
  await context.route("https://img.logo.dev/**", (route) =>
    route.fulfill({
      contentType: "image/svg+xml",
      body: standInLogo(new URL(route.request().url()).pathname.slice(1)),
    }),
  );
}

/** Gives every card of the seeded board a stand-in domain (DESIGN_LOGOS=1 only). */
async function setStandInDomains(page: Page): Promise<void> {
  const jobs = (await (await page.request.get("/api/v1/jobs")).json()) as {
    id: number;
    url: string | null;
  }[];
  for (const job of jobs) {
    const domain = standInDomain(job.url);
    if (!domain) continue;
    const answer = await page.request.patch(`/api/v1/jobs/${job.id}`, {
      headers: { "X-Requested-With": "jobcopilot" },
      data: { company_domain: domain },
    });
    expect(answer.ok(), `PATCH /jobs/${job.id} company_domain`).toBe(true);
  }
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
  const companyThread = threads.find((t) => t.title.startsWith("Tell me about")) ?? threads[0];
  const document = documents[0];
  const updates = (await (await page.request.get("/api/v1/gmail/updates?limit=100")).json()) as {
    items: { id: string; state: string }[];
  };
  const update = updates.items.find((u) => u.state === "board_updated") ?? updates.items[0];
  if (!job || !document || !thread || !companyThread || !update) {
    throw new Error("The mockup fixture is not loaded: run sh scripts/design_baseline.sh");
  }
  return {
    jobId: job.id,
    documentId: document.id,
    threadId: thread.id,
    companyThreadId: companyThread.id,
    updateId: update.id,
  };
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
      if (env.DESIGN_LOGOS && scheme === SCHEMES[0]) await setStandInDomains(page);
      const ids = await lookUpIds(page);
      for (const size of SIZES) {
        for (const route of SELECTED) {
          if (route.sizes && !route.sizes.includes(size.label)) continue;
          const target = route.signedIn ? page : signedOut;
          const label = `${route.name} ${size.label} ${scheme}`;
          await target.setViewportSize(size);
          target.removeAllListeners("console");
          target.removeAllListeners("pageerror");
          target.removeAllListeners("response");
          watch(target, label);
          const url = typeof route.path === "string" ? route.path : route.path(ids);
          await target.goto(url);
          await shoot(target, route.name, scheme, size.label, route.scrollTo, route.overlay);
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
