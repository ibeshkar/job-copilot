// The app shell in a real browser: security headers, keyboard navigation on a desktop
// viewport, and the narrow-screen layout (390x844). Saves the screenshots in test-results/screenshots.

import { expect, test, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, authStatus, ensureSignedIn, watchPage } from "./helpers";

const NAV_LABELS = [
  "Board",
  "Jobs",
  "ATS CV review",
  "Copilot chat",
  "Gmail tracking",
  "What I know about you",
  "Help",
  "Settings",
];

async function focusedName(page: Page): Promise<string> {
  return page.evaluate(() => {
    const element = document.activeElement as HTMLElement | null;
    if (!element || element === document.body) return "";
    return (element.getAttribute("aria-label") ?? element.textContent ?? "").trim();
  });
}

/** Waits until running CSS transitions (the drawer sliding in) have finished. */
async function settled(page: Page): Promise<void> {
  await page.evaluate(() =>
    Promise.all(document.getAnimations().map((animation) => animation.finished.catch(() => null))),
  );
}

test.describe("security headers", () => {
  test("pages carry the CSP and the fixed headers; the API route does not leak the backend", async ({
    page,
    request,
    baseURL,
  }) => {
    const response = await request.get("/login");
    const headers = response.headers();
    const csp = headers["content-security-policy"] ?? "";
    expect(csp).toContain("default-src 'self'");
    expect(csp).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).not.toContain("unsafe-eval");
    expect(csp).not.toMatch(/https?:/);
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["referrer-policy"]).toBe("same-origin");
    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["x-powered-by"]).toBeUndefined();

    // Every inline script Next wrote carries the nonce of this response.
    const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
    const html = await response.text();
    const inlineScripts = [...html.matchAll(/<script(?![^>]*\ssrc=)([^>]*)>/g)].map(
      (match) => match[1],
    );
    expect(inlineScripts.length).toBeGreaterThan(0);
    for (const attributes of inlineScripts) expect(attributes).toContain(`nonce="${nonce}"`);

    // The same-origin API route answers, and an unknown API path is the API's own 404 shape.
    const health = await request.get("/api/health");
    expect(health.ok()).toBe(true);
    expect(health.headers()["x-content-type-options"]).toBe("nosniff");
    const missing = await request.get("/api/v1/does-not-exist");
    expect(missing.status()).toBe(404);
    expect(((await missing.json()) as { error: { code: string } }).error.code).toBeTruthy();

    // A changing request without the CSRF header is refused by the API.
    const forged = await request.post("/api/v1/auth/logout");
    expect(forged.status()).toBe(403);

    // No address of the backend in anything the browser downloads.
    const problems = watchPage(page, baseURL!);
    const bodies: string[] = [];
    page.on("response", async (res) => {
      if (/\.(js|css)(\?|$)/.test(res.url())) bodies.push(await res.text().catch(() => ""));
    });
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(bodies.length).toBeGreaterThan(0);
    for (const body of bodies) {
      expect(body).not.toContain("API_ORIGIN");
      expect(body).not.toMatch(/127\.0\.0\.1:80\d\d/);
    }
    problems.assertNone();
  });
});

test.describe("desktop shell (1280x800)", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("keyboard navigation: skip link, sidebar, user menu", async ({ page, baseURL }) => {
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page);
    const status = await authStatus(page);

    // Landmarks and the page title.
    await expect(page).toHaveTitle("Board · Job-Copilot");
    await expect(page.getByRole("banner")).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveText(NAV_LABELS);
    await expect(nav.getByRole("link", { name: "Board" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("button", { name: "Open navigation" })).toBeHidden();
    if (status.offline_mode) await expect(page.getByTestId("offline-badge")).toBeVisible();

    // First Tab stop: the skip link, which becomes visible and moves focus into <main>.
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Board" })).toBeVisible();
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport();
    await page.keyboard.press("Enter");
    await expect(page.locator("#main-content")).toBeFocused();

    // Tab order from the top: skip link, brand, colour scheme, account menu, then the sidebar.
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Board" })).toBeVisible();
    const order: string[] = [];
    for (let presses = 0; presses < 12; presses += 1) {
      await page.keyboard.press("Tab");
      order.push(await focusedName(page));
    }
    expect(order[0]).toBe("Skip to main content");
    expect(order[1]).toBe("Job-Copilot, go to the board");
    expect(order[2]).toMatch(/^Switch to (dark|light) theme$/);
    expect(order[3]).toContain("Account menu for");
    expect(order.slice(4, 12)).toEqual(NAV_LABELS);

    // The focused control has a visible focus ring.
    const outline = await page.evaluate(
      () => getComputedStyle(document.activeElement!).outlineStyle,
    );
    expect(outline).not.toBe("none");

    // Enter on a sidebar link navigates; the new page is marked as current.
    await nav.getByRole("link", { name: "Jobs" }).focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/jobs$/);
    await expect(page).toHaveTitle("Jobs · Job-Copilot");
    await expect(nav.getByRole("link", { name: "Jobs" })).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "Board" })).not.toHaveAttribute(
      "aria-current",
      "page",
    );

    // The account menu opens with the keyboard, Escape closes it and focus returns.
    const userMenu = page.getByTestId("user-menu");
    await userMenu.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menu")).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Settings" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toBeHidden();
    await expect(userMenu).toBeFocused();

    // Every nav link loads its page: the address changes, the page has its own title, and the
    // main landmark holds exactly one h1 with the page's name (no error boundary instead).
    for (const label of NAV_LABELS) {
      const link = nav.getByRole("link", { name: label, exact: true });
      const href = await link.getAttribute("href");
      await link.click();
      // (The skip link used above may leave "#main-content" on the board's address.)
      await expect(page).toHaveURL(new RegExp(`${href}(#[\\w-]+)?$`));
      await expect(page).toHaveTitle(`${label} · Job-Copilot`);
      await expect(link).toHaveAttribute("aria-current", "page");
      const main = page.getByRole("main");
      await expect(main.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(main.getByRole("heading", { level: 1, name: label })).toBeVisible();
      await expect(page.getByText("This page ran into a problem")).toHaveCount(0);
    }

    // The component gallery does not exist in a production build.
    const gallery = await page.request.get("/dev/components");
    if (gallery.status() !== 404) {
      test.info().annotations.push({
        type: "note",
        description: "Dev server: /dev/components is available.",
      });
    }

    await page.goto("/board");
    await expect(page.getByRole("heading", { level: 1, name: "Board" })).toBeVisible();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/board-desktop.png`, fullPage: true });

    // Dark scheme: toggled with the keyboard, remembered across a reload.
    await page.getByRole("button", { name: "Switch to dark theme" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await expect(page.getByRole("heading", { level: 1, name: "Board" })).toBeVisible();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/board-desktop-dark.png`, fullPage: true });
    await page.getByRole("button", { name: "Switch to light theme" }).click();

    problems.assertNone();
  });
});

test.describe("narrow screen (390x844)", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("navigation lives in a drawer; nothing overflows", async ({ page, baseURL }) => {
    const problems = watchPage(page, baseURL!);
    await ensureSignedIn(page);

    // The sidebar is gone (not merely off-screen): its links cannot be focused.
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
    const burger = page.getByRole("button", { name: "Open navigation" });
    await expect(burger).toBeVisible();
    await expect(burger).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByRole("heading", { level: 1, name: "Board" })).toBeVisible();
    // The board's first action is there whether or not the shared account has jobs yet.
    await expect(page.getByRole("main").getByRole("button", { name: "Add job" })).toBeVisible();

    // No horizontal scrolling at 390px.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/board-mobile.png`, fullPage: true });

    // Open the drawer with the keyboard: a dialog with the same links, focus inside.
    await burger.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    await expect(drawer).toBeVisible();
    const nav = drawer.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveText(NAV_LABELS);
    await expect(nav.getByRole("link", { name: "Board" })).toHaveAttribute("aria-current", "page");
    for (let presses = 0; presses < 12; presses += 1) {
      await page.keyboard.press("Tab");
      expect(await drawer.evaluate((node) => node.contains(document.activeElement))).toBe(true);
    }
    await settled(page);
    await expect(nav.getByRole("link", { name: "Settings" })).toBeInViewport();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/nav-drawer-mobile.png` });

    // Escape closes it and gives focus back to the burger.
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await expect(page.getByRole("button", { name: "Open navigation" })).toBeFocused();

    // Choosing a link navigates and closes the drawer.
    await page.getByRole("button", { name: "Open navigation" }).click();
    await page
      .getByRole("dialog", { name: "Navigation" })
      .getByRole("link", { name: "ATS CV review" })
      .click();
    await expect(page).toHaveURL(/\/cv$/);
    await expect(page.getByRole("dialog", { name: "Navigation" })).toBeHidden();
    await expect(page.getByRole("heading", { level: 1, name: "ATS CV review" })).toBeVisible();
    const overflowCv = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowCv).toBeLessThanOrEqual(0);

    // The account menu still works at this width.
    await page.getByTestId("user-menu").click();
    await expect(page.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
    await page.keyboard.press("Escape");

    problems.assertNone();
  });

  test("the sign-in page fits a phone", async ({ page, context, baseURL }) => {
    await context.clearCookies();
    const problems = watchPage(page, baseURL!);
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    await page.screenshot({ path: `${SCREENSHOT_DIR}/login-mobile.png`, fullPage: true });
    problems.assertNone();
  });
});
