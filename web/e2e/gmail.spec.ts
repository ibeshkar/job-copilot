// Gmail application tracking in a real browser, against the real API in offline mode with the
// synthetic mailbox (data/fixtures/gmail/mailbox.json). No Google account is involved: the
// live Google sign-in cannot be exercised here.
//
// The journey (brief, section 6A): explanation and period before connecting -> connect the
// sample mailbox -> preview -> import -> a card exists for a previously sent application ->
// new sample mail -> Sync now -> the interview invitation moved the SAME card, and the page
// shows previous stage, date, source email and reason -> the ambiguous same-company reply
// waits in the review queue -> a second sync changes nothing -> undo -> reload: state kept ->
// resolve the review item -> disconnect: not connected, no "Sync now".
// Plus: the return from Google, a narrow-screen pass and a keyboard-only pass.

import { expect, test, type Page } from "@playwright/test";

import {
  SCREENSHOT_DIR,
  authStatus,
  ensureSignedIn,
  expectFillsWindow,
  watchPage,
} from "./helpers";

const CSRF = { "X-Requested-With": "jobcopilot" };
const SCOPE = "https://www.googleapis.com/auth/gmail.readonly";
const CONNECT_SAMPLE = "Connect the sample mailbox (fixture data)";
/** The application the journey follows (sent in the fixture's step 0, answered in step 1). */
const FOLLOWED = { title: "Machine Learning Engineer", company: "Nordlicht Robotics" };
const FOLLOWED_NAME = `${FOLLOWED.title} — ${FOLLOWED.company}`;
const INVITATION = "m020";
const AMBIGUOUS = "m021";

interface CardRef {
  id: number;
  title: string;
  company: string;
  status: string;
}

interface GmailStatus {
  state: string;
  imported: boolean;
  has_imported_data: boolean;
  next_sync_at: string | null;
  last_success_at: string | null;
  review_open: number;
  evidence_count: number;
}

interface EvidenceItem {
  message_id: string;
  job_id: number | null;
  outcome: string;
  move: { event_id: number; undone: boolean; from_status: string; to_status: string } | null;
}

async function getJson<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), `GET ${path}`).toBe(true);
  return (await response.json()) as T;
}

async function boardCards(page: Page): Promise<CardRef[]> {
  const board = await getJson<{ columns: { status: string; cards: CardRef[] }[] }>(
    page,
    "/api/v1/jobs/board",
  );
  return board.columns.flatMap((column) =>
    column.cards.map((card) => ({ ...card, status: column.status })),
  );
}

const gmailStatus = (page: Page) => getJson<GmailStatus>(page, "/api/v1/gmail/status");

async function evidence(page: Page): Promise<EvidenceItem[]> {
  const list = await getJson<{ items: EvidenceItem[] }>(page, "/api/v1/gmail/evidence?limit=200");
  return list.items;
}

/**
 * Forgets the test account's mailbox completely (connection, kept evidence, cards the import
 * created), so the journey starts from "not connected" with the sample mailbox at step 0.
 */
async function resetMailbox(page: Page): Promise<void> {
  const status = await gmailStatus(page);
  if (status.state === "connected" || status.state === "reconnect_needed") {
    const response = await page.request.post("/api/v1/gmail/disconnect", {
      headers: CSRF,
      data: { delete_imported_data: true, delete_created_cards: true },
    });
    expect(response.ok(), "disconnect before the test").toBe(true);
  } else if (status.state === "disconnected") {
    const response = await page.request.delete("/api/v1/gmail/data?delete_created_cards=true", {
      headers: CSRF,
    });
    expect(response.ok(), "delete imported data before the test").toBe(true);
  }
  expect((await gmailStatus(page)).state).toBe("not_connected");
}

async function noSidewaysScroll(page: Page, where: string): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `horizontal overflow ${where}`).toBeLessThanOrEqual(0);
}

/**
 * A picture of the whole page. The viewport is made as tall as the page for the shot, so the
 * fixed header and sidebar stay where a user sees them (a plain full-page capture paints
 * them in the middle of a long page).
 */
async function wholePage(page: Page, name: string): Promise<void> {
  const size = page.viewportSize();
  if (size === null) throw new Error("The test needs a fixed viewport.");
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${SCREENSHOT_DIR}/${name}` });
  await page.setViewportSize(size);
}

async function openGmail(page: Page): Promise<void> {
  await page.goto("/gmail");
  await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  await expect(page.getByTestId("gmail-page")).toBeVisible();
}

const pageState = (page: Page) => page.getByTestId("gmail-page");

/** The Inbox's settings: connection facts, the demo mailbox, the timeline, data controls. */
async function openSettings(page: Page): Promise<void> {
  await page.goto("/gmail?view=settings");
  await expect(page.getByRole("heading", { level: 1, name: "Inbox settings" })).toBeVisible();
  await expect(pageState(page)).toHaveAttribute("data-view", "settings");
}

async function openInbox(page: Page): Promise<void> {
  await page.goto("/gmail");
  await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  await expect(pageState(page)).toHaveAttribute("data-view", "inbox");
}

/** The Inbox row of one email. */
const inboxRow = (page: Page, messageId: string) =>
  page.locator(`[data-testid="inbox-row"][data-message-id="${messageId}"]`);

/** Ticks the consent box and connects the sample mailbox. */
async function connectSampleMailbox(page: Page): Promise<void> {
  await page.getByRole("checkbox", { name: /I have read this/ }).check();
  await page.getByRole("button", { name: CONNECT_SAMPLE }).click();
  await expect(pageState(page)).toHaveAttribute("data-state", "connected_not_imported");
}

async function previewAndImport(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Preview matches" }).click();
  await expect(page.getByTestId("gmail-preview")).toBeVisible();
  await page.getByRole("button", { name: "Import and start syncing" }).click();
  await expect(pageState(page)).toHaveAttribute("data-state", "imported");
}

/** Presses "Sync now" and waits until the sync finished and reported `result`. */
async function syncNow(page: Page, result: RegExp): Promise<void> {
  const sync = page.getByRole("button", { name: "Sync now" });
  await expect(sync).toBeEnabled();
  const finished = page.waitForResponse(
    async (response) => {
      if (!/\/api\/v1\/runs\//.test(response.url()) || !response.ok()) return false;
      const run = (await response.json()) as { kind: string; status: string };
      return run.kind === "gmail_sync" && run.status === "succeeded";
    },
    { timeout: 20_000 },
  );
  await sync.click();
  await finished;
  await expect(page.getByTestId("gmail-last-result")).toContainText(result);
  await expect(sync).toBeEnabled();
}

test.describe.configure({ mode: "serial" });

test.describe("Gmail tracking (offline, synthetic mailbox)", () => {
  test.beforeEach(async ({ page }) => {
    await ensureSignedIn(page);
    const status = await authStatus(page);
    test.skip(!status.offline_mode, "Needs the API in offline mode (JOBCOPILOT_OFFLINE=true).");
  });

  test.describe("desktop (1280x800)", () => {
    test.use({ viewport: { width: 1280, height: 800 } });

    test("explain, connect, preview, import, sync, review, undo, disconnect", async ({
      page,
      baseURL,
    }) => {
      test.setTimeout(120_000);
      const problems = watchPage(page, baseURL!);
      await resetMailbox(page);
      const cardsBefore = await boardCards(page);

      // ---- Not connected: the explanation comes first --------------------------------
      await openGmail(page);
      await expect(page).toHaveTitle("Inbox · Job-Copilot");
      await expect(pageState(page)).toHaveAttribute("data-state", "not_connected");
      await expect(page.getByTestId("gmail-not-connected")).toContainText("Gmail is not connected");
      await expect(
        page.getByRole("heading", { level: 2, name: "Before you connect" }),
      ).toBeVisible();
      await expect(page.getByText(SCOPE)).toBeVisible();
      await expect(
        page.getByRole("heading", { name: /The access: Read-only access to Gmail/ }),
      ).toBeVisible();
      for (const name of ["What is read", "What is stored", "What never happens"]) {
        await expect(page.getByRole("heading", { level: 3, name })).toBeVisible();
      }
      await expect(page.getByText(/German and\s+English/).first()).toBeVisible();
      await expect(page.getByText(/No message text and no attachment is stored/)).toBeVisible();
      await expect(page.getByText(/No email content is sent to an AI model/)).toBeVisible();
      await expect(page.getByText(/No email is sent, deleted, archived or labelled/)).toBeVisible();
      // Offline mode: everything is labelled as fixture data.
      await expect(
        page.getByRole("main").locator('[data-kind="origin"][data-value="fixture"]').first(),
      ).toBeVisible();

      // The period is part of the explanation and follows the selection.
      const windowText = page.getByTestId("gmail-window-text");
      await expect(windowText).toContainText(
        /^Mail from \d{4}-\d{2}-\d{2} until now, and new mail$/,
      );
      const from = new Date(Date.now() - 120 * 24 * 3600 * 1000).toISOString().slice(0, 10);
      await page.getByLabel("From").fill(from);
      await expect(windowText).toHaveText(`Mail from ${from} until now, and new mail`);

      // Consent gates the one primary action; there is nothing to sync yet.
      const connect = page.getByRole("button", { name: CONNECT_SAMPLE });
      await expect(connect).toBeDisabled();
      await expect(page.getByRole("button", { name: "Sync now" })).toHaveCount(0);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await wholePage(page, "gmail-consent.png");

      await connectSampleMailbox(page);

      // ---- Connected, nothing imported: preview first --------------------------------
      await expect(
        page.getByRole("heading", { level: 2, name: "Find your past applications" }),
      ).toBeVisible();
      await expect(page.getByTestId("gmail-account")).toContainText("@example.com");
      await expect(page.getByTestId("gmail-account")).toContainText("Fixture data");
      await expect(page.getByRole("button", { name: "Sync now" })).toHaveCount(0);
      await expect(page.getByLabel("From")).toHaveValue(from);
      await expect(page.getByLabel("Gmail label (optional)")).toBeVisible();
      await expect(
        page.getByLabel("Gmail label (optional)").locator("option", { hasText: "Jobsuche" }),
      ).toHaveCount(1);

      await page.getByRole("button", { name: "Preview matches" }).click();
      const preview = page.getByTestId("gmail-preview");
      await expect(preview).toBeVisible();
      const newCards = page.getByTestId("gmail-preview-group-create");
      await expect(newCards.getByRole("heading", { name: "New cards (6)" })).toBeVisible();
      await expect(
        newCards.getByText("Bewerbung als Machine Learning Engineer (m/w/d) – Referenz NR-2041"),
      ).toBeVisible();
      await expect(newCards.getByText(FOLLOWED_NAME)).toBeVisible();
      const linked = page.getByTestId("gmail-preview-group-link");
      await expect(linked.getByRole("heading", { name: "Linked to a card (2)" })).toBeVisible();
      await expect(linked.getByText(/same requisition id NR-2041/)).toBeVisible();
      await expect(preview.getByText("nordlicht-robotics.example").first()).toBeVisible();
      // A portal receipt (LinkedIn) is found as an application, too.
      await expect(
        newCards.getByText("Your application was sent to Kupferwerk Analytics"),
      ).toBeVisible();
      await wholePage(page, "gmail-preview.png");

      // Nothing was imported by previewing.
      expect(await boardCards(page)).toHaveLength(cardsBefore.length);
      expect((await gmailStatus(page)).evidence_count).toBe(0);

      // Reopening the page shows the stored preview; it is not run again.
      let previewStarts = 0;
      page.on("request", (request) => {
        if (request.method() === "POST" && request.url().endsWith("/api/v1/gmail/preview")) {
          previewStarts += 1;
        }
      });
      await page.reload();
      await expect(page.getByTestId("gmail-preview")).toBeVisible();
      await expect(
        page
          .getByTestId("gmail-preview-group-create")
          .getByRole("heading", { name: "New cards (6)" }),
      ).toBeVisible();
      expect(previewStarts).toBe(0);

      // ---- The user chooses to import -------------------------------------------------
      await expect(
        page.getByRole("checkbox", { name: "Create cards for past applications" }),
      ).toBeChecked();
      await page.getByRole("button", { name: "Import and start syncing" }).click();
      await expect(pageState(page)).toHaveAttribute("data-state", "imported");
      // The Inbox: the Synced chip, Sync now, Settings and the three tabs.
      await expect(pageState(page)).toHaveAttribute("data-view", "inbox");
      await expect(page.getByRole("button", { name: "Sync now" })).toBeEnabled();
      await expect(page.getByTestId("gmail-last-result")).toContainText("6 cards created");
      await expect(page.getByTestId("gmail-sync-chip")).toContainText("Synced");
      for (const name of ["All updates", /^Needs review/, "Job alerts"]) {
        await expect(page.getByRole("tab", { name })).toBeVisible();
      }
      // The connection's facts are under Settings.
      await openSettings(page);
      await expect(page.getByTestId("gmail-last-success")).not.toContainText("Not yet");
      await expect(page.getByTestId("gmail-next-sync")).toContainText("every");

      // The board has a card for the previously sent application.
      const afterImport = await boardCards(page);
      expect(afterImport).toHaveLength(cardsBefore.length + 6);
      const followed = afterImport.find(
        (card) => card.title === FOLLOWED.title && card.company === FOLLOWED.company,
      );
      expect(followed, "a card for the sent application").toBeTruthy();
      expect(followed!.status).toBe("applied");
      const cardId = followed!.id;

      // ---- New mail arrives, Sync now -------------------------------------------------
      await page.getByRole("button", { name: "Deliver the next sample emails" }).click();
      await expect(page.getByTestId("gmail-fixture-delivered")).toBeVisible();
      await syncNow(page, /3 cards moved, 1 message needs your review/);

      // The interview invitation moved the SAME card to Interview.
      const afterSync = await boardCards(page);
      expect(afterSync).toHaveLength(afterImport.length);
      expect(afterSync.find((card) => card.id === cardId)?.status).toBe("interview");

      // Settings' timeline shows the previous stage, the date, the source email and the reason.
      const moved = page.locator(
        `[data-testid="gmail-timeline-entry"][data-message-id="${INVITATION}"]`,
      );
      await expect(moved).toHaveAttribute("data-job-id", String(cardId));
      await expect(moved.getByRole("heading", { level: 3 })).toHaveText(FOLLOWED_NAME);
      await expect(moved.getByRole("link", { name: FOLLOWED_NAME })).toHaveAttribute(
        "href",
        `/board?job=${cardId}`,
      );
      const change = moved.getByTestId("stage-change");
      await expect(change).toHaveAttribute("data-from", "applied");
      await expect(change).toHaveAttribute("data-to", "interview");
      await expect(change).toContainText("Applied");
      await expect(change).toContainText("Interview");
      await expect(moved.getByTestId("gmail-move-date").locator("time")).toHaveAttribute(
        "datetime",
        /^\d{4}-\d{2}-\d{2}T/,
      );
      await expect(moved.getByTestId("gmail-move-source")).toHaveText(`gmail:${INVITATION}`);
      await expect(moved.getByTestId("gmail-move-reason")).toContainText(
        "Interview invitation from Nordlicht Robotics",
      );
      await expect(moved.getByTestId("gmail-move-reason")).toContainText("same email thread");
      await expect(
        moved.getByText("Einladung zum Vorstellungsgespräch", { exact: false }).first(),
      ).toBeVisible();
      await expect(page.getByTestId("gmail-never-inferred")).toContainText(
        "Silence is never treated as a rejection",
      );
      await expect(page.getByTestId("gmail-never-inferred")).toContainText(
        "recruiter's interest alone never creates an application",
      );
      await moved.scrollIntoViewIfNeeded();
      await wholePage(page, "gmail-timeline.png");

      // ---- The Inbox: the same move as an update, with its evidence and no email text ---
      await openInbox(page);
      const invitationRow = inboxRow(page, INVITATION);
      await expect(invitationRow).toContainText("Nordlicht Robotics");
      await expect(invitationRow).toContainText("Interview invitation");
      await expect(invitationRow).toContainText("Board updated");
      await invitationRow.getByRole("link").click();
      const event = page.getByTestId("inbox-event");
      await expect(event.getByRole("heading", { level: 2 })).toContainText(
        "Einladung zum Vorstellungsgespräch",
      );
      await expect(event.getByTestId("inbox-open-in-gmail")).toHaveText(
        "Sample message, not in Gmail",
      );
      // The company first, its domain second; the page header alone says "Fixture data".
      await expect(event.getByTestId("inbox-sender")).toHaveText("Nordlicht Robotics");
      await expect(event.getByText("Fixture data")).toHaveCount(0);
      await expect(page.getByText("Fixture data", { exact: true })).toHaveCount(1);
      await expect(event).toContainText("Interview invitation");
      await expect(event.getByTestId("inbox-detected")).toContainText(
        "In the subject: “einladung zum vorstellungsgespräch”",
      );
      const application = event.getByRole("region", { name: "Application updated" });
      await expect(application).toContainText(FOLLOWED.title);
      await expect(application.getByTestId("stage-change")).toHaveAttribute("data-from", "applied");
      await expect(application.getByTestId("stage-change")).toHaveAttribute("data-to", "interview");
      await expect(application.getByRole("link", { name: "View application" })).toHaveAttribute(
        "href",
        `/board?job=${cardId}`,
      );
      // The fixture's invitation asks for slots; it names no time, so none is proposed.
      await expect(event.getByTestId("inbox-interview")).toHaveCount(0);
      // Nothing of the email's text is on the page, only its subject and the matched words.
      await expect(page.getByText("Bitte nennen Sie uns zwei Termine")).toHaveCount(0);
      await expectFillsWindow(page, "the Inbox");
      await page.screenshot({ path: `${SCREENSHOT_DIR}/gmail-inbox.png` });

      // The ambiguous same-company reply waits under "Needs review".
      await page.getByRole("tab", { name: "Needs review: 1 waiting" }).click();
      await expect(page).toHaveURL(/tab=review/);
      await expect(page.getByTestId("inbox-row")).toHaveCount(1);
      await expect(page.getByTestId("inbox-row")).toHaveAttribute("data-message-id", AMBIGUOUS);
      const queue = page.getByTestId("gmail-review-item");
      await expect(queue).toHaveCount(1);
      await expect(queue).toHaveAttribute("data-message-id", AMBIGUOUS);
      await expect(queue.getByTestId("gmail-review-reason")).toContainText(
        "2 cards at this employer fit",
      );
      await expect(
        queue.getByRole("radio", { name: /Platform Engineer — Falkenberg Systems/ }),
      ).toBeVisible();
      await expect(
        queue.getByRole("radio", { name: /Backend Engineer — Falkenberg Systems/ }),
      ).toBeVisible();
      await expectFillsWindow(page, "the Inbox, needs review");
      await page
        .getByTestId("inbox-event")
        .screenshot({ path: `${SCREENSHOT_DIR}/gmail-review.png` });

      // ---- Sync again: no duplicate cards, no duplicate transitions --------------------
      const evidenceBefore = await evidence(page);
      const movesBefore = evidenceBefore.filter((item) => item.move !== null).length;
      const historyBefore = await getJson<unknown[]>(page, `/api/v1/jobs/${cardId}/history`);
      const rowsBefore = await page.request.get("/api/v1/gmail/updates?limit=100");
      await syncNow(page, /No new application mail\./);
      const evidenceAfter = await evidence(page);
      expect(await boardCards(page)).toHaveLength(afterSync.length);
      expect(evidenceAfter).toHaveLength(evidenceBefore.length);
      expect(evidenceAfter.filter((item) => item.move !== null)).toHaveLength(movesBefore);
      expect(await getJson<unknown[]>(page, `/api/v1/jobs/${cardId}/history`)).toHaveLength(
        historyBefore.length,
      );
      expect((await gmailStatus(page)).review_open).toBe(1);
      const rowsAfter = await page.request.get("/api/v1/gmail/updates?limit=100");
      expect(await rowsAfter.json()).toEqual(await rowsBefore.json());
      await expect(page.getByTestId("inbox-row")).toHaveCount(1);

      // ---- Undo the move from the Inbox --------------------------------------------------
      await page.getByRole("tab", { name: "All updates" }).click();
      await inboxRow(page, INVITATION).getByRole("link").click();
      await application
        .getByRole("button", { name: `Undo change: ${FOLLOWED_NAME} back to Applied` })
        .click();
      const dialog = page.getByRole("dialog", { name: "Undo this change?" });
      await expect(dialog).toBeVisible();
      await expect(dialog).toContainText("goes back from Interview to Applied");
      await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
      await dialog.getByRole("button", { name: "Undo change" }).click();
      await expect(dialog).toBeHidden();
      await expect(page.getByTestId("gmail-notice")).toContainText(
        "The change was undone: the card is back at Applied.",
      );
      await expect(application.getByTestId("inbox-undone")).toBeVisible();
      await expect(application.getByRole("button", { name: /^Undo change/ })).toHaveCount(0);
      await expect(inboxRow(page, INVITATION)).toContainText("Change undone");
      expect((await boardCards(page)).find((card) => card.id === cardId)?.status).toBe("applied");

      // Settings' timeline says the same; an older move of the card says why it has no Undo.
      await openSettings(page);
      const applied = evidenceAfter.filter(
        (item) => item.outcome === "moved" || item.outcome === "linked",
      ).length;
      await page.getByRole("button", { name: `Show all ${applied} changes` }).click();
      await expect(page.getByTestId("gmail-timeline-entry")).toHaveCount(applied);
      await expect(moved).toHaveAttribute("data-undo", "undone");
      await expect(moved.getByTestId("gmail-move-undone")).toContainText("Undone.");
      await expect(moved.getByRole("button", { name: /Undo this move/ })).toHaveCount(0);
      const older = page
        .locator('[data-testid="gmail-timeline-entry"][data-undo="superseded"]')
        .first();
      await expect(older.getByTestId("gmail-move-no-undo")).toContainText(
        "only a card's most recent move can be undone",
      );

      // ---- Reload: the state persists -------------------------------------------------
      await page.reload();
      await expect(pageState(page)).toHaveAttribute("data-state", "imported");
      await expect(page.getByRole("button", { name: "Sync now" })).toBeEnabled();
      await expect(moved).toHaveAttribute("data-undo", "undone");
      expect((await boardCards(page)).find((card) => card.id === cardId)?.status).toBe("applied");
      // The same email does not move the card again.
      await syncNow(page, /No new application mail\./);
      expect((await boardCards(page)).find((card) => card.id === cardId)?.status).toBe("applied");

      // ---- Resolve the review item: it leaves "Needs review" ----------------------------
      await page.goto("/gmail?tab=review");
      const item = page.getByTestId("gmail-review-item");
      await expect(item).toHaveCount(1);
      const link = item.getByRole("button", { name: /^Link message to card:/ });
      await expect(link).toBeDisabled();
      await item.getByRole("radio", { name: /Backend Engineer — Falkenberg Systems/ }).check();
      await link.click();
      await expect(page.getByTestId("gmail-notice")).toContainText("The message was linked.");
      await expect(page.getByTestId("gmail-review-item")).toHaveCount(0);
      await expect(page.getByTestId("inbox-empty")).toContainText("Nothing needs your review");
      await expect(page.getByRole("tab", { name: "Needs review: 0 waiting" })).toBeVisible();
      const backend = (await boardCards(page)).find(
        (card) => card.title === "Backend Engineer" && card.company === "Falkenberg Systems",
      );
      expect(backend?.status).toBe("interview");

      // ---- Disconnect (in Settings) -------------------------------------------------------
      await openSettings(page);
      await page.getByRole("button", { name: "Disconnect Gmail" }).click();
      const confirm = page.getByRole("dialog", { name: "Disconnect Gmail?" });
      await expect(confirm).toContainText("The scheduled sync stops");
      await expect(
        confirm.getByRole("checkbox", { name: "Also delete the imported email evidence" }),
      ).not.toBeChecked();
      await expect(
        confirm.getByRole("checkbox", {
          name: "Also delete the cards that were created from email",
        }),
      ).toBeDisabled();
      await confirm.getByRole("button", { name: "Disconnect Gmail" }).click();
      await expect(confirm).toBeHidden();
      await expect(pageState(page)).toHaveAttribute("data-state", "disconnected");
      await expect(page.getByTestId("gmail-not-connected")).toContainText("Gmail is not connected");
      await expect(page.getByTestId("gmail-notice")).toContainText("Gmail was disconnected");
      await expect(page.getByRole("button", { name: "Sync now" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: CONNECT_SAMPLE })).toBeDisabled();
      const ended = await gmailStatus(page);
      expect(ended.state).toBe("disconnected");
      expect(ended.next_sync_at).toBeNull();
      // The cards stay; what was kept can still be deleted separately.
      expect(await boardCards(page)).toHaveLength(afterSync.length);
      await expect(page.getByRole("button", { name: "Delete imported data" })).toBeEnabled();

      // ---- Delete imported data (separately) -------------------------------------------
      await page.getByRole("button", { name: "Delete imported data" }).click();
      const remove = page.getByRole("dialog", { name: "Delete imported data?" });
      await remove
        .getByRole("checkbox", { name: "Also delete the cards that were created from email" })
        .check();
      await remove.getByRole("button", { name: "Delete imported data" }).click();
      await expect(remove).toBeHidden();
      await expect(page.getByTestId("gmail-notice")).toContainText("Imported data was deleted");
      await expect(pageState(page)).toHaveAttribute("data-state", "not_connected");
      expect(await boardCards(page)).toHaveLength(cardsBefore.length);
      expect((await gmailStatus(page)).has_imported_data).toBe(false);

      problems.assertNone();
    });

    test("the return from Google is explained from a fixed list and the address is cleaned", async ({
      page,
      baseURL,
    }) => {
      const problems = watchPage(page, baseURL!);
      await resetMailbox(page);

      await page.goto("/gmail?gmail=error&reason=gmail_oauth_denied");
      const notice = page.getByTestId("gmail-return-notice");
      await expect(notice).toContainText("Gmail was not connected");
      await expect(notice).toContainText("You did not allow the access");
      await expect(page).toHaveURL(/\/gmail$/);
      await page.reload();
      await expect(page.getByTestId("gmail-not-connected")).toBeVisible();
      await expect(page.getByTestId("gmail-return-notice")).toHaveCount(0);

      // An unknown code gets the general text; nothing from the address is rendered.
      await page.goto(
        `/gmail?gmail=error&reason=${encodeURIComponent('<img src=x onerror="alert(1)">hacked')}`,
      );
      await expect(page.getByTestId("gmail-return-notice")).toContainText(
        "Connecting Gmail didn't work",
      );
      await expect(page.getByText("hacked")).toHaveCount(0);
      await expect(page.locator("main img")).toHaveCount(0);
      await expect(page).toHaveURL(/\/gmail$/);

      // "connected" in the address proves nothing: the server says no mailbox is connected.
      await page.goto("/gmail?gmail=connected");
      await expect(page.getByTestId("gmail-not-connected")).toBeVisible();
      await expect(page.getByTestId("gmail-return-notice")).toHaveCount(0);
      await expect(page).toHaveURL(/\/gmail$/);

      problems.assertNone();
    });

    test("keyboard only: from the page to a connected mailbox; dark scheme", async ({
      page,
      baseURL,
    }) => {
      const problems = watchPage(page, baseURL!);
      await resetMailbox(page);
      await openGmail(page);
      await expect(page.getByTestId("gmail-window-text")).toContainText("Mail from");

      // Skip link first, then into the page's own controls.
      await page.keyboard.press("Tab");
      await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page.locator("#main-content")).toBeFocused();

      const checkbox = page.getByRole("checkbox", { name: /I have read this/ });
      const focusedIsCheckbox = () => checkbox.evaluate((node) => node === document.activeElement);
      const visited: string[] = [];
      for (let presses = 0; presses < 20 && !(await focusedIsCheckbox()); presses += 1) {
        await page.keyboard.press("Tab");
        visited.push(
          await page.evaluate(() => {
            const element = document.activeElement as HTMLElement | null;
            const id = element?.getAttribute("id");
            const label = id ? document.querySelector(`label[for="${id}"]`)?.textContent : null;
            return (
              label ??
              element?.getAttribute("aria-label") ??
              element?.textContent ??
              ""
            ).trim();
          }),
        );
      }
      await expect(checkbox).toBeFocused();
      // The date inputs come before the consent box, in reading order.
      expect(visited.findIndex((name) => name.startsWith("From"))).toBeGreaterThanOrEqual(0);
      expect(visited.findIndex((name) => name.startsWith("Until"))).toBeGreaterThan(
        visited.findIndex((name) => name.startsWith("From")),
      );
      const ring = await page.evaluate(() => {
        const input = document.activeElement as HTMLElement;
        const box = input.closest(".mantine-Checkbox-inner") ?? input;
        return [getComputedStyle(input).outlineStyle, getComputedStyle(box).outlineStyle];
      });
      expect(ring.some((style) => style !== "none")).toBe(true);

      await page.keyboard.press("Space");
      await expect(checkbox).toBeChecked();
      await page.keyboard.press("Tab");
      const connect = page.getByRole("button", { name: CONNECT_SAMPLE });
      await expect(connect).toBeFocused();
      expect(await connect.evaluate((node) => getComputedStyle(node).outlineStyle)).not.toBe(
        "none",
      );
      await page.keyboard.press("Enter");
      await expect(pageState(page)).toHaveAttribute("data-state", "connected_not_imported");
      await expect(page.getByRole("button", { name: "Preview matches" })).toBeVisible();

      // Dark scheme, switched with the keyboard.
      await page.getByRole("button", { name: "Switch to dark theme" }).focus();
      await page.keyboard.press("Enter");
      await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
      await page.getByRole("button", { name: "Preview matches" }).focus();
      await page.keyboard.press("Enter");
      await expect(page.getByTestId("gmail-preview")).toBeVisible();
      await wholePage(page, "gmail-preview-dark.png");
      await page.getByRole("button", { name: "Switch to light theme" }).click();
      await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");

      await resetMailbox(page);
      problems.assertNone();
    });
  });

  test.describe("narrow screen (390x844)", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("every state fits a phone", async ({ page, baseURL }) => {
      test.setTimeout(90_000);
      const problems = watchPage(page, baseURL!);
      await resetMailbox(page);

      await openGmail(page);
      await expect(page.getByTestId("gmail-window-text")).toContainText("Mail from");
      await noSidewaysScroll(page, "before connecting");
      await wholePage(page, "gmail-mobile-consent.png");

      await connectSampleMailbox(page);
      await noSidewaysScroll(page, "connected, before the preview");
      await previewAndImport(page);
      await noSidewaysScroll(page, "after the import");

      await openSettings(page);
      await page.getByRole("button", { name: "Deliver the next sample emails" }).click();
      await expect(page.getByTestId("gmail-fixture-delivered")).toBeVisible();
      await syncNow(page, /3 cards moved/);
      await expect(
        page.locator(`[data-testid="gmail-timeline-entry"][data-message-id="${INVITATION}"]`),
      ).toBeVisible();
      await noSidewaysScroll(page, "settings with the timeline");
      await wholePage(page, "gmail-mobile-settings.png");

      // The Inbox on a phone: the list, then one update with a Back button.
      await openInbox(page);
      await expect(inboxRow(page, INVITATION)).toBeVisible();
      await expect(page.getByTestId("inbox-event")).toHaveCount(0);
      await noSidewaysScroll(page, "the Inbox list");
      await wholePage(page, "gmail-mobile.png");
      await inboxRow(page, INVITATION).getByRole("link").click();
      await expect(page.getByTestId("inbox-event")).toBeVisible();
      await expect(inboxRow(page, INVITATION)).toBeHidden();
      await noSidewaysScroll(page, "an open update");
      await wholePage(page, "gmail-mobile-update.png");
      await page.getByRole("button", { name: "Back to the Inbox" }).click();
      await expect(inboxRow(page, INVITATION)).toBeVisible();
      await page.getByRole("tab", { name: "Needs review: 1 waiting" }).click();
      await page.getByTestId("inbox-row").first().getByRole("link").click();
      await expect(page.getByTestId("gmail-review-item")).toHaveCount(1);
      await noSidewaysScroll(page, "a message under review");
      await openSettings(page);

      // The confirmation dialog fits as well.
      await page.getByRole("button", { name: "Disconnect Gmail" }).click();
      const confirm = page.getByRole("dialog", { name: "Disconnect Gmail?" });
      await expect(confirm).toBeVisible();
      await noSidewaysScroll(page, "with the disconnect dialog open");
      await page.keyboard.press("Escape");
      await expect(confirm).toBeHidden();
      await expect(pageState(page)).toHaveAttribute("data-state", "imported");

      await resetMailbox(page);
      problems.assertNone();
    });
  });
});
