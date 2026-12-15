// The Help page's guided tutorials in a real browser: every tutorial is completed, each
// practice action is done on the real components, and no write request reaches the API
// (practice data lives in the page only). Saves test-results/screenshots/help-*.png.

import { expect, test, type Page } from "@playwright/test";

import { SCREENSHOT_DIR, ensureSignedIn, ownAccount, watchPage } from "./helpers";

const player = (page: Page) => page.getByTestId("tutorial-player");
const status = (page: Page) => page.getByTestId("practice-status");

async function next(page: Page): Promise<void> {
  await player(page).getByRole("button", { name: "Next", exact: true }).click();
}

async function open(page: Page, title: string): Promise<void> {
  await page.getByTestId("tutorial-item").filter({ hasText: title }).click();
  await expect(player(page).getByRole("heading", { level: 2, name: title })).toBeVisible();
  await expect(page.getByTestId("tutorial-step")).toHaveText("Step 1 of 3");
}

async function finish(page: Page, title: string, pageLabel: string, href: string) {
  await expect(player(page).getByRole("link", { name: `Open ${pageLabel}` })).toHaveAttribute(
    "href",
    href,
  );
  await player(page)
    .getByRole("button", { name: `Done: ${title}` })
    .click();
  await expect(status(page)).toContainText("Tutorial finished.");
  await expect(page.getByTestId("tutorial-item").filter({ hasText: title })).toContainText("Done");
}

test("completing every tutorial sends no write request", async ({ page, baseURL }) => {
  test.setTimeout(90_000);
  const problems = watchPage(page, baseURL!);
  await ensureSignedIn(page, ownAccount("help"));

  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET" && new URL(request.url()).pathname.startsWith("/api/")) {
      writes.push(`${request.method()} ${request.url()}`);
    }
  });

  await page.goto("/help");
  await expect(page.getByRole("heading", { level: 1, name: "Help" })).toBeVisible();
  await expect(page.getByText("Practice changes won't affect your board.")).toBeVisible();

  // Save your first job: search, save, open the card.
  await expect(page.getByTestId("practice-target")).toBeVisible();
  await player(page).getByRole("textbox", { name: "Role or job title" }).fill("Android");
  await player(page).getByRole("button", { name: "Search", exact: true }).click();
  await expect(status(page)).toContainText("one sample role was found");
  await next(page);
  await player(page).getByRole("button", { name: "Save", exact: true }).click();
  await expect(status(page)).toContainText("Saved:");
  await page.screenshot({ path: `${SCREENSHOT_DIR}/help-practice.png` });
  await next(page);
  await player(page).getByRole("heading", { name: "Senior Android Engineer" }).click();
  await finish(page, "Save your first job", "Find jobs", "/jobs");

  // Review your CV: read a finding, accept the fix, export.
  await open(page, "Review your CV");
  await player(page).locator("summary", { hasText: "Skills the posting asks for" }).click();
  await expect(status(page)).toContainText("each finding explains");
  await next(page);
  await player(page)
    .getByRole("button", { name: /^Accept/ })
    .first()
    .click();
  await expect(status(page)).toContainText("Accepted:");
  await next(page);
  await player(page).getByRole("button", { name: "Export as Word" }).click();
  await finish(page, "Review your CV", "CV Studio", "/cv");

  // Track an application: move through the card's menu, undo, plan a next step.
  await open(page, "Track an application");
  await player(page).getByRole("button", { name: "Move or open Senior Android Engineer" }).click();
  await page.getByRole("menuitem", { name: "Applied" }).click();
  await expect(status(page)).toContainText("Moved: the card is in Applied.");
  await next(page);
  await player(page).getByRole("button", { name: "Undo", exact: true }).click();
  await expect(status(page)).toContainText("Undone:");
  await next(page);
  await player(page).getByRole("textbox", { name: "Next action" }).fill("Call the recruiter");
  await player(page).getByRole("button", { name: "Save next action" }).click();
  await expect(player(page).getByTestId("job-card")).toContainText("Call the recruiter");
  await finish(page, "Track an application", "Applications", "/board");

  // Connect Gmail: pick a label, accept a detected move, undo it.
  await open(page, "Connect Gmail");
  await player(page).getByRole("combobox", { name: "Gmail label the app may read" }).click();
  await page.getByRole("option", { name: "Job applications" }).click();
  await expect(status(page)).toContainText("only messages with that label are read");
  await next(page);
  await player(page).getByRole("button", { name: "Accept the move" }).click();
  await expect(status(page)).toContainText("Accepted:");
  await next(page);
  await player(page).getByRole("button", { name: "Undo", exact: true }).click();
  await expect(status(page)).toContainText("Undone:");
  await finish(page, "Connect Gmail", "Inbox", "/gmail");

  // Research a company: send a question, read the cards.
  await open(page, "Research a company");
  await player(page).getByRole("textbox").fill("What does Nordlicht Robotics do?");
  await page.keyboard.press("Enter");
  await expect(status(page)).toContainText("Sent:");
  await next(page);
  await expect(player(page).getByTestId("company-card")).toBeVisible();
  await next(page);
  await expect(player(page).getByTestId("salary-card")).toBeVisible();
  await finish(page, "Research a company", "Copilot Chat", "/chat");

  // Get new jobs every day (P9): save the search, check it daily, show the new jobs.
  await open(page, "Get new jobs every day");
  await player(page).getByRole("button", { name: "Save search" }).click();
  await expect(status(page)).toContainText("Saved:");
  await next(page);
  await player(page)
    .getByRole("switch", { name: /Check daily/ })
    .click();
  await expect(status(page)).toContainText("runs every day at 07:00");
  await next(page);
  await player(page).getByRole("button", { name: /New/ }).click();
  await expect(status(page)).toContainText("only the new jobs are listed");
  await finish(page, "Get new jobs every day", "Find jobs", "/jobs");

  // Progress is kept in this browser. (Six tutorials since P9.)
  await page.reload();
  await expect(page.getByTestId("tutorial-item")).toHaveCount(6);
  for (const item of await page.getByTestId("tutorial-item").all()) {
    await expect(item).toContainText("Done");
  }

  expect(writes, "practice must not write").toEqual([]);
  problems.assertNone();
});
