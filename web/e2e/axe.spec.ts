// What: automated accessibility checks with axe-core on every main route, in the light and the
//       dark colour scheme: no violation of impact "serious" or "critical" is allowed. Both
//       sign-in pages are checked signed out; every other route with an account that has a
//       job, a CV, the sample mailbox (one Inbox update that moved a card) and a saved search
//       with results, so the pages show their real content, not only their empty states.
// Why: accessibility.spec.ts checks the keyboard path, control names and reduced motion by
//      hand; axe adds the rule set nobody checks by eye (ARIA roles and attributes, labels,
//      landmarks, contrast of the rendered page in both schemes, duplicate ids, …).
// Setup goes through the API and the UI as fixtures; the checks themselves only read pages.

import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";

import { authStatus, ensureSignedIn, ownAccount } from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
const CV_FIXTURE = path.resolve(
  process.env.ATS_FIXTURE_DIR ?? path.join(process.cwd(), "..", "data", "fixtures", "ats"),
  "two_column_header_table.pdf",
);
const ACCOUNT = ownAccount("axe");
const SCHEMES = ["light", "dark"] as const;
const BLOCKING = new Set(["serious", "critical"]);

interface Ids {
  jobId: number;
  documentId: number;
  searchId: number;
}

async function post(page: Page, url: string, data?: object): Promise<{ id?: string | number }> {
  const response = await page.request.post(url, { headers: CSRF, data: data ?? {} });
  expect(response.ok(), `POST ${url}: ${await response.text()}`).toBe(true);
  return (await response.json()) as { id?: string | number };
}

async function waitForRun(page: Page, runId: string): Promise<void> {
  await expect
    .poll(
      async () =>
        ((await (await page.request.get(`/api/v1/runs/${runId}`)).json()) as { status: string })
          .status,
      { timeout: 30_000, message: `run ${runId}` },
    )
    .toBe("succeeded");
}

/** A job, a CV, the sample mailbox with one update that moved a card, and a saved search. */
async function seed(page: Page): Promise<Ids> {
  const job = await post(page, "/api/v1/jobs", {
    url: "https://jobs.axe-probe.example/role",
    title: "Accessibility Probe Engineer",
    company: "Kontrast Werke GmbH",
  });

  await post(page, "/api/v1/gmail/fixture/connect", { consent_acknowledged: true });
  await waitForRun(page, String((await post(page, "/api/v1/gmail/preview")).id));
  await waitForRun(
    page,
    String((await post(page, "/api/v1/gmail/import", { create_cards: true })).id),
  );
  await post(page, "/api/v1/gmail/fixture/advance");
  await waitForRun(page, String((await post(page, "/api/v1/gmail/sync")).id));

  await page.goto("/cv");
  await page.locator('input[type="file"]').first().setInputFiles(CV_FIXTURE);
  await page.waitForURL(/\/cv\/\d+/, { timeout: 30_000 });
  const documentId = Number(/\/cv\/(\d+)/.exec(page.url())![1]);

  await page.goto("/jobs");
  await page.getByRole("button", { name: "Use the example search" }).click();
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByTestId("search-status")).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(/\/jobs\?search=\d+/);
  const searchId = Number(new URL(page.url()).searchParams.get("search"));

  return { jobId: Number(job.id), documentId, searchId };
}

function signedInRoutes(ids: Ids): string[] {
  return [
    "/overview",
    "/welcome",
    "/board",
    "/board?view=list",
    `/board/${ids.jobId}`,
    `/board/${ids.jobId}/interview`,
    "/interview",
    "/jobs",
    `/jobs?search=${ids.searchId}`,
    "/jobs/sources",
    "/cv",
    `/cv/${ids.documentId}`,
    `/cv/${ids.documentId}?tab=tailor`,
    `/cv/${ids.documentId}?tab=versions`,
    "/gmail",
    "/gmail?tab=review",
    "/gmail?tab=alerts",
    "/gmail?view=settings",
    "/chat",
    "/memory",
    "/help",
    "/settings",
  ];
}

/** Runs axe on the page as it is and returns one line per serious or critical violation. */
async function blockingViolations(page: Page, label: string): Promise<string[]> {
  const result = await new AxeBuilder({ page }).analyze();
  return result.violations
    .filter((violation) => BLOCKING.has(violation.impact ?? ""))
    .flatMap((violation) =>
      violation.nodes.map(
        (node) =>
          `${label} · ${violation.impact} · ${violation.id}: ${violation.help} · ` +
          `${node.target.join(" ")} · ${node.html.replace(/\s+/g, " ").slice(0, 200)}`,
      ),
    );
}

async function openSettled(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
}

async function newContextPage(browser: Browser, baseURL: string, scheme: string) {
  // Reduced motion: axe reads colours of the page at rest, not halfway through a fade.
  const context = await browser.newContext({
    baseURL,
    colorScheme: scheme as "light" | "dark",
    reducedMotion: "reduce",
    viewport: { width: 1280, height: 800 },
  });
  return { context, page: await context.newPage() };
}

/** The seeded content of the account, or nothing when it hasn't been seeded yet. */
async function lookUp(page: Page): Promise<Ids | null> {
  const get = async <T>(url: string) => (await (await page.request.get(url)).json()) as T;
  const jobs = await get<{ id: number; title: string }[]>("/api/v1/jobs");
  const documents = await get<{ id: number }[]>("/api/v1/ats/documents");
  const searches = await get<{ id: number }[]>("/api/v1/discovery/searches");
  const job = jobs.find((j) => j.title === "Accessibility Probe Engineer");
  if (!job || !documents[0] || !searches[0]) return null;
  return { jobId: job.id, documentId: documents[0].id, searchId: searches[0].id };
}

test.describe("axe: no serious or critical violations", () => {
  for (const scheme of SCHEMES) {
    test(`sign-in pages (${scheme})`, async ({ browser, baseURL }) => {
      const { context, page } = await newContextPage(browser, baseURL!, scheme);
      const found: string[] = [];
      for (const url of ["/login", "/register"]) {
        await openSettled(page, url);
        found.push(...(await blockingViolations(page, `${url} (${scheme})`)));
      }
      await context.close();
      expect(found, "serious or critical axe violations").toEqual([]);
    });

    test(`main routes (${scheme})`, async ({ browser, baseURL }) => {
      test.setTimeout(300_000);
      const { context, page } = await newContextPage(browser, baseURL!, scheme);
      await ensureSignedIn(page, ACCOUNT);
      test.skip(!(await authStatus(page)).offline_mode, "Needs the API in offline mode.");
      // The first scheme seeds the account; the second finds the same content.
      const ids = (await lookUp(page)) ?? (await seed(page));
      const found: string[] = [];
      for (const url of signedInRoutes(ids)) {
        await openSettled(page, url);
        found.push(...(await blockingViolations(page, `${url} (${scheme})`)));
      }
      await context.close();
      expect(found, "serious or critical axe violations").toEqual([]);
    });
  }
});
