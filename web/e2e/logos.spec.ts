// Company logos in a real browser (docs/design/prompts/P3-logos.md, "Done when").
//
// The stack is offline, so no test may reach Logo.dev: every request to img.logo.dev is
// answered here (a tiny picture or a 404). To see logos at all, the tests that need them
// answer GET /auth/status with "not offline"; nothing else about the API changes.
//
//  - offline mode (the real answer): initials, and not one request to img.logo.dev;
//  - online with a key: the image address carries the key, the size, retina, WebP and
//    fallback=404; the referrer is the site's origin only; the picture covers the initials;
//  - a 404 (Logo.dev has no logo): initials, asked once, never again;
//  - the Settings switch off (saved with the account): no request;
//  - no key on the web server: no request.
//
// Needs the web server's key (playwright.config.ts sets a placeholder, E2E_LOGO_KEY); on a
// stack without one the online tests are skipped.

import { expect, test, type BrowserContext, type Page, type Request } from "@playwright/test";

import { E2E_PASSWORD, ownAccount, watchPage } from "./helpers";

const KEY = process.env.E2E_LOGO_KEY ?? "pk_e2e_placeholder_key";
const HEADERS = { "X-Requested-With": "jobcopilot" };
const DOMAIN = "wellenreiter-mode.de";
// A 1x1 transparent PNG: any picture will do, the browser only has to draw it.
const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
  "base64",
);

const POSTING = [
  "Senior Android Engineer",
  "Wellenreiter Mode SE, Berlin (hybrid)",
  "",
  "About the role: you build our shopping app for Android with a small product team and own",
  "features from the first sketch to the release in the store.",
  "",
  "Tasks",
  "- Build new features in Kotlin and Jetpack Compose",
  "- Improve start-up time and stability of the app",
  "- Review code and help two junior engineers grow",
  "",
  "Requirements",
  "- Five years of Android development with Kotlin",
  "- Experience with coroutines, Compose and automated tests",
  "- Good English; German is a plus",
  "",
  "Synthetic sample posting for the end-to-end tests; the company is made up.",
].join("\n");

let email = "";
let jobId = 0;

/** Registers this file's own account and adds one card whose link names the employer. */
test.beforeAll(async ({ browser, baseURL }) => {
  const context = await browser.newContext({ baseURL });
  const page = await context.newPage();
  email = ownAccount("logos");
  const registered = await page.request.post("/api/v1/auth/register", {
    headers: HEADERS,
    data: { display_name: "Logo Tester", email, password: E2E_PASSWORD },
  });
  expect(registered.ok(), "registration must be open on the e2e stack").toBe(true);
  const created = await page.request.post("/api/v1/jobs", {
    headers: HEADERS,
    data: {
      title: "Senior Android Engineer",
      company: "Wellenreiter Mode SE",
      url: `https://careers.${DOMAIN}/jobs/senior-android-engineer`,
      text: POSTING,
    },
  });
  expect(created.ok(), `POST /api/v1/jobs: ${await created.text()}`).toBe(true);
  jobId = ((await created.json()) as { id: number }).id;
  await context.close();
});

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/overview$/);
  await page.goto("/board");
}

/** Pretends the server is online (offline_mode: false); the rest of the answer is real. */
async function pretendOnline(context: BrowserContext): Promise<void> {
  await context.route("**/api/v1/auth/status", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), offline_mode: false } });
  });
}

/** Answers every request to img.logo.dev here and records it. */
async function answerLogos(context: BrowserContext, status: 200 | 404): Promise<Request[]> {
  const seen: Request[] = [];
  await context.route("https://img.logo.dev/**", (route) => {
    seen.push(route.request());
    return status === 200
      ? route.fulfill({ status, contentType: "image/png", body: PIXEL })
      : route.fulfill({ status, contentType: "text/plain", body: "not found" });
  });
  return seen;
}

/** The card's logo on the board, once the board has drawn its cards. */
async function cardLogo(page: Page) {
  const card = page.getByTestId("job-card").filter({ hasText: "Wellenreiter Mode SE" });
  await expect(card).toBeVisible();
  return card.getByTestId("company-logo");
}

/** True when the web server hands the browser a Logo.dev key. */
async function serverHasKey(page: Page): Promise<boolean> {
  const html = await (await page.request.get("/login")).text();
  return html.includes(KEY);
}

test("the card's domain comes from its link, and the job details show it", async ({ page }) => {
  await signIn(page);
  const job = (await (await page.request.get(`/api/v1/jobs/${jobId}`)).json()) as {
    company_domain: string | null;
    company_domain_source: string | null;
  };
  expect(job.company_domain).toBe(DOMAIN);
  expect(job.company_domain_source).toBe("posting");
  await page.goto(`/board/${jobId}`);
  await expect(page.getByTestId("company-domain")).toContainText(
    `${DOMAIN}, from the posting link`,
  );
});

test("offline mode: initials and not one request to Logo.dev", async ({ page, baseURL }) => {
  const problems = watchPage(page, baseURL!); // fails on any request to another origin
  await signIn(page);
  const logo = await cardLogo(page);
  await expect(logo).toHaveAttribute("data-kind", "initials");
  await expect(logo.locator("[data-initials]")).toHaveAttribute("data-initials", "WM");
  await page.goto(`/board/${jobId}`);
  await expect(page.getByTestId("company-logo").first()).toHaveAttribute("data-kind", "initials");
  problems.assertNone();
});

test.describe("with a key and online", () => {
  test.beforeEach(async ({ page }) => {
    test.skip(!(await serverHasKey(page)), "The web server has no Logo.dev key.");
  });

  test("loads the logo with the documented address and an origin-only referrer", async ({
    page,
    context,
    baseURL,
  }) => {
    await pretendOnline(context);
    const seen = await answerLogos(context, 200);
    await signIn(page);
    const logo = await cardLogo(page);
    await expect(logo).toHaveAttribute("data-loaded", "");
    const image = logo.locator("img");
    await expect(image).toHaveAttribute("referrerpolicy", "origin");
    await expect(image).toHaveAttribute("alt", "");
    await expect(image).toHaveAttribute("loading", "lazy");

    const request = seen.find((r) => new URL(r.url()).pathname === `/${DOMAIN}`);
    expect(request, "a request for the card's domain").toBeTruthy();
    const url = new URL(request!.url());
    expect(Object.fromEntries(url.searchParams)).toEqual({
      token: KEY,
      size: "32",
      retina: "true",
      format: "webp",
      fallback: "404",
    });
    const referer = (await request!.allHeaders())["referer"] ?? "";
    expect(referer, "only the site's origin, no path").toBe(`${new URL(baseURL!).origin}/`);

    // The job details: 48 px.
    await page.goto(`/board/${jobId}`);
    await expect(page.getByTestId("company-logo").first()).toHaveAttribute("data-size", "48");
    await expect(page.getByTestId("company-logo").first()).toHaveAttribute("data-loaded", "");
    expect(seen.some((r) => new URL(r.url()).searchParams.get("size") === "48")).toBe(true);
  });

  test("a 404 shows initials and is not asked again", async ({ page, context }) => {
    await pretendOnline(context);
    const seen = await answerLogos(context, 404);
    await signIn(page);
    const logo = await cardLogo(page);
    await expect(logo).toHaveAttribute("data-kind", "initials");
    await expect(logo.locator("img")).toHaveCount(0);
    await page.waitForTimeout(500);
    const forCard = seen.filter((r) => new URL(r.url()).searchParams.get("size") === "32");
    expect(forCard).toHaveLength(1);
  });

  test("the Settings switch turns logos off for the account: no request", async ({
    page,
    context,
  }) => {
    await pretendOnline(context);
    const seen = await answerLogos(context, 200);
    await signIn(page);
    await page.goto("/settings");
    const toggle = page.getByRole("switch", { name: /Show company logos/ });
    await expect(toggle).toBeEnabled();
    await expect(toggle).toBeChecked();
    const saved = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/settings/display") && r.request().method() === "PUT",
    );
    await toggle.click({ force: true });
    expect((await saved).ok()).toBe(true);
    await expect(toggle).not.toBeChecked();

    seen.length = 0;
    await page.goto("/board");
    const logo = await cardLogo(page);
    await expect(logo).toHaveAttribute("data-kind", "initials");
    await page.waitForTimeout(500);
    expect(seen, "no request to img.logo.dev with the switch off").toHaveLength(0);

    // Back on, for the other tests (the switch is saved with the account).
    const restored = await page.request.put("/api/v1/settings/display", {
      headers: HEADERS,
      data: { company_logos: true },
    });
    expect(restored.ok()).toBe(true);
  });

  test("without a key on the web server: initials, no request", async ({ page, context }) => {
    await pretendOnline(context);
    const seen = await answerLogos(context, 200);
    // Take the key out of every page the server sends (it is part of the page's data).
    await context.route(
      (url) => url.pathname === "/board" || url.pathname === "/login",
      async (route) => {
        const response = await route.fetch();
        const body = (await response.text()).replaceAll(KEY, "");
        await route.fulfill({ response, body });
      },
    );
    await signIn(page);
    await page.reload();
    expect(await page.content(), "the key is gone from the page").not.toContain(KEY);
    const logo = await cardLogo(page);
    await expect(logo).toHaveAttribute("data-kind", "initials");
    await page.waitForTimeout(500);
    expect(seen, "no request to img.logo.dev without a key").toHaveLength(0);
  });
});
