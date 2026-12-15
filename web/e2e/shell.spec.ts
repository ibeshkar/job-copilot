// The app shell in a real browser: security headers, keyboard navigation on a desktop
// viewport, and the narrow-screen layout (390x844). Saves the screenshots in test-results/screenshots.

import { expect, test, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, authStatus, ensureSignedIn, watchPage } from "./helpers";

const NAV_LABELS = [
  "Overview",
  "Find jobs",
  "Applications",
  "CV Studio",
  "Interview prep",
  "Inbox",
  "Copilot Chat",
  "Memory",
  "Help",
  "Settings",
];

/** The Inbox link also says how many messages wait for review, when there are any. */
const INBOX_TEXT = /^Inbox(\d+, \d+ messages? to review)?$/;
const NAV_TEXT = NAV_LABELS.map((label) => (label === "Inbox" ? INBOX_TEXT : label));

function navLinkName(label: string): string | RegExp {
  return label === "Inbox" ? /^Inbox\b/ : label;
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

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
  test("images: Logo.dev is allowed, any other origin is blocked by the CSP", async ({
    page,
    context,
  }) => {
    // Both answered here: nothing leaves the machine. A 1x1 PNG stands in for a logo.
    const pixel = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
      "base64",
    );
    await context.route("https://img.logo.dev/**", (route) =>
      route.fulfill({ contentType: "image/png", body: pixel }),
    );
    const reachedElsewhere: string[] = [];
    await context.route("https://elsewhere.example/**", (route) => {
      reachedElsewhere.push(route.request().url());
      return route.fulfill({ contentType: "image/png", body: pixel });
    });
    await page.goto("/login");
    const result = await page.evaluate(async () => {
      const violations: string[] = [];
      document.addEventListener("securitypolicyviolation", (event) =>
        violations.push(`${event.effectiveDirective} ${event.blockedURI}`),
      );
      const load = (src: string) =>
        new Promise<string>((resolve) => {
          const image = new Image();
          image.onload = () => resolve("loaded");
          image.onerror = () => resolve("blocked");
          image.src = src;
        });
      const logo = await load("https://img.logo.dev/acme.com?token=pk_test_123&size=32");
      const elsewhere = await load("https://elsewhere.example/tracker.png");
      await new Promise((resolve) => setTimeout(resolve, 100));
      return { logo, elsewhere, violations };
    });
    expect(result.logo).toBe("loaded");
    expect(result.elsewhere).toBe("blocked");
    expect(result.violations).toEqual(["img-src https://elsewhere.example/tracker.png"]);
    expect(reachedElsewhere, "the browser never even asked").toEqual([]);
  });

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
    // The one other origin: company logo images from Logo.dev (P3), in img-src and nowhere else.
    const directives = csp.split(/;\s*/);
    expect(directives).toContain("img-src 'self' data: blob: https://img.logo.dev");
    for (const directive of directives.filter((d) => !d.startsWith("img-src"))) {
      expect(directive).not.toMatch(/https?:/);
    }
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
    await expect(page).toHaveTitle("Applications · Job-Copilot");
    await expect(page.getByRole("banner")).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveText(NAV_TEXT);
    await expect(nav.getByRole("link", { name: "Applications" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
    // A top-level page has no breadcrumb (plan, deviation 5).
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Open navigation" })).toBeHidden();
    if (status.offline_mode) await expect(page.getByTestId("offline-badge")).toBeVisible();

    // First Tab stop: the skip link, which becomes visible and moves focus into <main>.
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport();
    await page.keyboard.press("Enter");
    await expect(page.locator("#main-content")).toBeFocused();

    // Tab order from the top: skip link, the sidebar (logo, links), then the header (search,
    // notifications, colour scheme, account menu).
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    const order: string[] = [];
    for (let presses = 0; presses < NAV_LABELS.length + 6; presses += 1) {
      await page.keyboard.press("Tab");
      order.push(await focusedName(page));
    }
    expect(order[0]).toBe("Skip to main content");
    expect(order[1]).toBe("Job-Copilot, go to Overview");
    expect(order.slice(2, 2 + NAV_LABELS.length)).toEqual(
      NAV_TEXT.map((text) => (typeof text === "string" ? text : expect.stringMatching(text))),
    );
    expect(order[2 + NAV_LABELS.length]).toMatch(/^Open search( ⌘K| Ctrl K)?$/);
    expect(order[3 + NAV_LABELS.length]).toMatch(/^Notifications(, (\d|more than 9) unread)?$/);
    expect(order[4 + NAV_LABELS.length]).toMatch(/^Switch to (dark|light) theme$/);
    expect(order[5 + NAV_LABELS.length]).toContain("Account menu for");

    // The focused control has a visible focus ring.
    const outline = await page.evaluate(
      () => getComputedStyle(document.activeElement!).outlineStyle,
    );
    expect(outline).not.toBe("none");

    // Enter on a sidebar link navigates; the new page is marked as current.
    await nav.getByRole("link", { name: "Find jobs" }).focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/jobs$/);
    await expect(page).toHaveTitle("Find jobs · Job-Copilot");
    await expect(nav.getByRole("link", { name: "Find jobs" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(nav.getByRole("link", { name: "Applications" })).not.toHaveAttribute(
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
      // Every link opens its own page (Overview and Interview prep since P6): the <h1> and
      // <title> are the link's label, and the link is then the current page.
      const heading = label;
      const link = nav.getByRole("link", { name: navLinkName(label), exact: true });
      const href = (await link.getAttribute("href")) ?? "";
      await link.click();
      // (The skip link used above may leave "#main-content" on the board's address.)
      await expect(page).toHaveURL(new RegExp(`${escapeRegExp(href)}(#[\\w-]+)?$`));
      await expect(page).toHaveTitle(`${heading} · Job-Copilot`);
      await expect(link).toHaveAttribute("aria-current", "page");
      const main = page.getByRole("main");
      await expect(main.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(main.getByRole("heading", { level: 1, name: heading })).toBeVisible();
      await expect(page.getByText("This page ran into a problem")).toHaveCount(0);
    }

    // A nested page shows where it sits, and the breadcrumb leads back.
    await page.goto("/jobs/sources");
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "Find jobs" })).toHaveAttribute("href", "/jobs");
    await expect(crumbs.getByText("Job sources")).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "Find jobs" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    // The component gallery does not exist in a production build.
    const gallery = await page.request.get("/dev/components");
    if (gallery.status() !== 404) {
      test.info().annotations.push({
        type: "note",
        description: "Dev server: /dev/components is available.",
      });
    }

    await page.goto("/board");
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    await page.screenshot({ path: `${SCREENSHOT_DIR}/board-desktop.png`, fullPage: true });

    // Dark scheme: toggled with the keyboard, remembered across a reload.
    await page.getByRole("button", { name: "Switch to dark theme" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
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
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    // The board's first action is there whether or not the shared account has jobs yet.
    await expect(
      page.getByRole("main").getByRole("button", { name: "Add application" }),
    ).toBeVisible();

    // No horizontal scrolling at 390px.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    // The header's controls never cover each other (offline, the "demo data" badge takes room
    // too). The logo once slid under the search button and took its clicks.
    const overlaps = await page.evaluate(() => {
      const boxes = [
        ...document.querySelectorAll("header a, header button, header .mantine-Badge-root"),
      ]
        .map((element) => ({ element, box: element.getBoundingClientRect() }))
        .filter(({ box }) => box.width > 0 && box.height > 0);
      const found: string[] = [];
      boxes.forEach((a, i) =>
        boxes.slice(i + 1).forEach((b) => {
          if (a.element.contains(b.element) || b.element.contains(a.element)) return;
          const x = Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left);
          const y = Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top);
          if (x > 0.5 && y > 0.5) {
            found.push(
              `${a.element.getAttribute("aria-label") ?? a.element.textContent} × ${b.element.getAttribute("aria-label") ?? b.element.textContent}`,
            );
          }
        }),
      );
      return found;
    });
    expect(overlaps).toEqual([]);
    await page.getByRole("button", { name: "Open search" }).click({ trial: true, timeout: 2_000 });
    await page.screenshot({ path: `${SCREENSHOT_DIR}/board-mobile.png`, fullPage: true });

    // Open the drawer with the keyboard: a dialog with the same links, focus inside.
    await burger.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    await expect(drawer).toBeVisible();
    const nav = drawer.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveText(NAV_TEXT);
    await expect(nav.getByRole("link", { name: "Applications" })).toHaveAttribute(
      "aria-current",
      "page",
    );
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
      .getByRole("link", { name: "CV Studio" })
      .click();
    await expect(page).toHaveURL(/\/cv$/);
    await expect(page.getByRole("dialog", { name: "Navigation" })).toBeHidden();
    await expect(page.getByRole("heading", { level: 1, name: "CV Studio" })).toBeVisible();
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
