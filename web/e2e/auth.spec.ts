// The sign-up journey against the real API through the same-origin route:
// register -> lands on /board -> reload stays signed in -> sign out.
// On a server that no longer accepts registrations (a second run against the same stack) the
// first step signs in with the same account instead, and says so in the report.

import { expect, test } from "@playwright/test";

import {
  E2E_EMAIL,
  authStatus,
  ensureSignedIn,
  ownAccount,
  register,
  signIn,
  watchPage,
} from "./helpers";

// Registration is tested with a new address, so other files may have created E2E_EMAIL first.
const NEW_ACCOUNT = ownAccount("auth");

test.describe("account", () => {
  test("register, land on the board, stay signed in after a reload, sign out", async ({
    page,
    baseURL,
  }) => {
    const problems = watchPage(page, baseURL!);

    // A signed-out visitor is sent to sign-in and the page they wanted is remembered.
    await page.goto("/board");
    await expect(page).toHaveURL(/\/login\?next=%2Fboard$/);
    await expect(page).toHaveTitle("Sign in · Job-Copilot");

    const status = await authStatus(page);
    const email = status.registration_open ? NEW_ACCOUNT : E2E_EMAIL;
    if (status.registration_open) {
      await page.getByRole("link", { name: "Create an account" }).click();
      await expect(page).toHaveURL(/\/register/);
      await expect(
        page.getByRole("heading", { level: 1, name: "Create your account" }),
      ).toBeVisible();
      await register(page, email);
    } else {
      test.info().annotations.push({
        type: "note",
        description:
          "Registration is closed on this server: signed in with the existing test account.",
      });
      await expect(page.getByText("New accounts are closed on this server.")).toBeVisible();
      await signIn(page);
    }

    // Lands on the board, inside the app shell.
    await expect(page).toHaveURL(/\/board$/);
    await expect(page).toHaveTitle("Applications · Job-Copilot");
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    await expect(page.getByTestId("user-menu")).toContainText("Ada Example");

    // The session cookie is HttpOnly: scripts cannot read it.
    const cookies = await page.context().cookies();
    const session = cookies.find((cookie) => cookie.name === "jc_session");
    expect(session?.httpOnly).toBe(true);
    expect(session?.sameSite).toBe("Lax");
    expect(await page.evaluate(() => document.cookie)).not.toContain("jc_session");

    // Reload: still signed in, same page.
    await page.reload();
    await expect(page).toHaveURL(/\/board$/);
    await expect(page.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible();
    await expect(page.getByTestId("user-menu")).toContainText("Ada Example");

    // "/" opens Overview for a signed-in visitor (since P6; it used to be the board).
    await page.goto("/");
    await expect(page).toHaveURL(/\/overview$/);
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();

    // Sign out through the user menu.
    await page.getByTestId("user-menu").click();
    await expect(page.getByText(`Signed in as ${email}`)).toBeVisible();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();

    // The session is gone on the server and in the browser.
    expect((await page.context().cookies()).some((cookie) => cookie.name === "jc_session")).toBe(
      false,
    );
    await page.goto("/board");
    await expect(page).toHaveURL(/\/login\?next=%2Fboard$/);

    problems.assertNone();
  });

  test("wrong credentials show one generic message", async ({ page, baseURL }) => {
    const problems = watchPage(page, baseURL!);
    await page.goto("/login");
    await page.getByRole("textbox", { name: "Email" }).fill("nobody@example.com");
    await page.getByRole("textbox", { name: "Password", exact: true }).fill("not-the-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert", { name: "Couldn't sign you in" })).toContainText(
      "Wrong email or password.",
    );
    await expect(page).toHaveURL(/\/login$/);
    problems.assertNone();
  });

  test("after sign-in the visitor returns to the page they asked for, never to another site", async ({
    page,
  }) => {
    // Make sure the shared account exists, then start signed out.
    await ensureSignedIn(page);
    await page.context().clearCookies();
    await page.goto("/settings?tab=usage");
    await expect(page).toHaveURL(/\/login\?next=%2Fsettings%3Ftab%3Dusage$/);
    await signIn(page);
    await expect(page).toHaveURL(/\/settings\?tab=usage$/);
    await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();

    await page.getByTestId("user-menu").click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);

    for (const hostile of [
      "https://evil.example/",
      "//evil.example/",
      "/\\evil.example",
      "javascript:alert(1)",
    ]) {
      await page.goto(`/login?next=${encodeURIComponent(hostile)}`);
      await signIn(page);
      await expect(page, hostile).toHaveURL(/\/overview$/);
      await page.getByTestId("user-menu").click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      await expect(page).toHaveURL(/\/login$/);
    }
  });
});
