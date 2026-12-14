// What: shared steps for the end-to-end tests.
// Why: every test needs a signed-in session, and every test should fail when the page logs an
//      error, breaks the Content-Security-Policy, or asks another origin for anything.

import { expect, type Page } from "@playwright/test";

export const E2E_EMAIL = process.env.E2E_EMAIL ?? "e2e@example.com";
export const E2E_PASSWORD = process.env.E2E_PASSWORD ?? "correct-horse-battery-e2e";
export const E2E_NAME = "Ada Example";
// Inside Playwright's output folder: gitignored, and cleared at the start of every run.
export const SCREENSHOT_DIR = "test-results/screenshots";

export interface AuthStatus {
  registration_open: boolean;
  offline_mode: boolean;
}

export async function authStatus(page: Page): Promise<AuthStatus> {
  const response = await page.request.get("/api/v1/auth/status");
  expect(response.ok(), "GET /api/v1/auth/status through the same-origin route").toBe(true);
  return (await response.json()) as AuthStatus;
}

/**
 * Collects what must never happen on a page: console errors (a CSP violation is one),
 * uncaught exceptions, and requests to any origin but the app's own.
 * Call `problems.assertNone()` at the end of the test.
 */
export function watchPage(page: Page, baseURL: string) {
  const origin = new URL(baseURL).origin;
  const found: string[] = [];
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    // A 401 from GET /auth/me is how the app learns that nobody is signed in.
    if (/Failed to load resource.*\b401\b/.test(text)) return;
    found.push(`console error: ${text}`);
  });
  page.on("pageerror", (error) => found.push(`page error: ${error.message}`));
  page.on("request", (request) => {
    const url = request.url();
    if (url.startsWith("data:") || url.startsWith("blob:") || url.startsWith("about:")) return;
    if (new URL(url).origin !== origin) found.push(`request to another origin: ${url}`);
  });
  return {
    found,
    assertNone: () =>
      expect(found, "console errors, CSP violations or foreign requests").toEqual([]),
  };
}

/**
 * A test account of its own for one spec file, so its journey starts from an empty board even
 * when other files ran first on the same stack. Used only while registration is open; on a
 * stack that accepts no new accounts the shared E2E_EMAIL account is used instead.
 */
export function ownAccount(label: string): string {
  return `${label}-${Date.now().toString(36)}@example.com`;
}

/** Fills and submits the sign-up form. Expects to be on /register. */
export async function register(page: Page, email: string = E2E_EMAIL): Promise<void> {
  await page.getByRole("textbox", { name: "Your name" }).fill(E2E_NAME);
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
}

/** Fills and submits the sign-in form. Expects to be on /login. */
export async function signIn(page: Page, email: string = E2E_EMAIL): Promise<void> {
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/**
 * Ends on /board with a session: registers the test account while the server still accepts
 * registrations (a fresh stack), otherwise signs in with it (which lands on Overview first). `email` (from `ownAccount`) picks
 * a spec file's own account; it falls back to the shared one when registration is closed.
 */
export async function ensureSignedIn(
  page: Page,
  email: string = E2E_EMAIL,
): Promise<"registered" | "signed-in"> {
  const { registration_open: open } = await authStatus(page);
  const account = open ? email : E2E_EMAIL;
  if (open) {
    // The account may exist already when registration stays open (ALLOW_REGISTRATION=true).
    const attempt = await page.request.post("/api/v1/auth/register", {
      headers: { "X-Requested-With": "jobcopilot" },
      data: { display_name: E2E_NAME, email: account, password: E2E_PASSWORD },
    });
    if (attempt.ok()) {
      await page.goto("/board");
      await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
      return "registered";
    }
  }
  await page.goto("/login");
  await signIn(page, account);
  await expect(page).toHaveURL(/\/overview$/);
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  await page.goto("/board");
  await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
  return "signed-in";
}

export async function signOut(page: Page): Promise<void> {
  await page.getByTestId("user-menu").click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

/** The two window sizes at which a workspace page must not scroll (docs/design/prompts/RULES.md). */
export const FILL_WINDOW_SIZES = [
  { width: 1585, height: 992 },
  { width: 1280, height: 800 },
] as const;

/**
 * Workspace pages fill the window, not more: at 1585 × 992 and 1280 × 800 the page itself does
 * not scroll (its panes scroll on their own). Checks the page on screen at both sizes, then
 * puts the window back to the size it had.
 */
export async function expectFillsWindow(page: Page, label: string): Promise<void> {
  const before = page.viewportSize();
  for (const size of FILL_WINDOW_SIZES) {
    await page.setViewportSize(size);
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight), {
        message: `${label} at ${size.width} × ${size.height}: page taller than the window by`,
      })
      .toBeLessThanOrEqual(0);
  }
  if (before) await page.setViewportSize(before);
}
