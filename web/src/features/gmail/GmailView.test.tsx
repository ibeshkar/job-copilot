import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { IDEMPOTENCY_HEADER } from "@/lib/api";
import { apiError, makeRun } from "@/test/fixtures";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import { GmailView } from "./GmailView";
import {
  connectedStatus,
  consentRoute,
  importedStatus,
  makeBoard,
  makeCard,
  makeEvidence,
  makePreview,
  makePreviewRow,
  makeReviewItem,
  makeReviewUpdate,
  makeStatus,
  makeUpdate,
  makeUpdates,
  mockApi,
  P,
  type CallInit,
  type Routes,
} from "./test-utils";
import type { GmailStatus } from "./types";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

// The Inbox (`/gmail`); `/gmail?view=settings` for the connection, demo and data controls.
beforeEach(() => fakeNavigation.reset("/gmail"));
const openSettings = () => fakeNavigation.reset("/gmail?view=settings");

const SYNC_RESULT = {
  ok: true,
  mode: "incremental",
  data_origin: "live",
  scanned: 4,
  bodies_read: 3,
  stored: 4,
  duplicates: 1,
  cards_created: 0,
  cards_moved: 3,
  linked: 0,
  review_added: 1,
  alerts_imported: 0,
  complete: true,
  message: "3 card(s) moved, 1 message(s) need your review",
};

/** A whole server for the page: change `routes` or `state.status` to move it on. */
function server(status: GmailStatus, options: { offline?: boolean } = {}) {
  const state = { status };
  const routes: Routes = {
    GET: {
      [P.authStatus]: { offline_mode: options.offline ?? false, registration_open: false },
      [P.status]: () => state.status,
      [P.consent]: consentRoute({ data_origin: options.offline ? "fixture" : "live" }),
      [P.labels]: [
        { id: "INBOX", name: "INBOX", type: "system", data_origin: "live" },
        { id: "Label_jobs", name: "Jobsuche", type: "user", data_origin: "live" },
      ],
      [P.preview]: { run: null, preview: null },
      [P.latestSync]: { run: null, result: null },
      [P.review]: { items: [], open_count: 0 },
      [P.evidence]: { items: [], total: 0 },
      [P.updates]: makeUpdates([]),
      [P.board]: makeBoard([makeCard({ id: 1 })]),
    },
    POST: {},
    PUT: {},
    DELETE: {},
  };
  return { state, routes, api: mockApi(routes) };
}

const syncButton = () => screen.queryByRole("button", { name: "Sync now" });
const pageState = async (expected: string) =>
  waitFor(() => expect(screen.getByTestId("gmail-page")).toHaveAttribute("data-state", expected));

describe("<GmailView> — one view per mailbox state", () => {
  it("not connected: explanation and Connect Gmail; no Sync now", async () => {
    server(makeStatus());
    renderWithProviders(<GmailView />);
    await pageState("not_connected");
    expect(screen.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
    expect(screen.getByTestId("gmail-not-connected")).toHaveTextContent("Gmail is not connected.");
    expect(
      await screen.findByRole("heading", { level: 2, name: "Before you connect" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Connect Gmail" })).toBeDisabled();
    expect(syncButton()).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Review queue" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Disconnect and data" })).not.toBeInTheDocument();
  });

  it("not configured: the administrator has to set it up; the missing settings are listed", async () => {
    server(
      makeStatus({
        configured: false,
        missing_settings: ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "TOKEN_ENCRYPTION_KEY"],
      }),
    );
    renderWithProviders(<GmailView />);
    await pageState("not_configured");
    const setup = await screen.findByTestId("gmail-setup-needed");
    expect(setup).toHaveTextContent("The administrator has not set up Gmail on this server");
    expect(within(setup).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /Connect/ })).not.toBeInTheDocument();
    expect(syncButton()).not.toBeInTheDocument();
  });

  it("offline mode: the action connects the sample mailbox and everything is labelled fixture data", async () => {
    server(makeStatus({ configured: false, offline_mode: true, fixture_available: true }), {
      offline: true,
    });
    renderWithProviders(<GmailView />);
    await pageState("not_connected");
    expect(
      await screen.findByRole("button", { name: "Connect the sample mailbox (fixture data)" }),
    ).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Connect Gmail" })).not.toBeInTheDocument();
    expect(screen.getAllByText("Fixture data").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByTestId("gmail-setup-needed")).not.toBeInTheDocument();
  });

  it("connected, not imported: choose the period and a label, Preview is the one primary action", async () => {
    server(connectedStatus());
    renderWithProviders(<GmailView />);
    await pageState("connected_not_imported");
    expect(
      await screen.findByRole("heading", { level: 2, name: "Find your past applications" }),
    ).toBeVisible();
    expect(screen.getByLabelText("From")).toHaveValue("2026-09-03");
    const label = screen.getByRole("combobox", { name: "Gmail label (optional)" });
    await waitFor(() =>
      expect(
        within(label)
          .getAllByRole("option")
          .map((option) => option.textContent),
      ).toEqual(["All mail in the period", "INBOX", "Jobsuche"]),
    );
    expect(screen.getByRole("button", { name: "Preview matches" })).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: "Import and start syncing" }),
    ).not.toBeInTheDocument();
    expect(syncButton()).not.toBeInTheDocument();
    expect(screen.getByTestId("gmail-last-success")).toHaveTextContent("Not yet");
    expect(screen.getByRole("button", { name: "Disconnect Gmail" })).toBeEnabled();
  });

  it("imported: the Inbox with the Synced chip, Settings, Sync now and the review count on its tab", async () => {
    const { routes } = server(importedStatus({ review_open: 1, data_origin: "fixture" }));
    routes.GET![P.updates] = makeUpdates([makeUpdate(), makeReviewUpdate()]);
    routes.GET![P.latestSync] = {
      run: makeRun({ id: "old", kind: "gmail_sync", subject: "gmail:1", status: "succeeded" }),
      result: SYNC_RESULT,
    };
    renderWithProviders(<GmailView />);
    await pageState("imported");

    expect(screen.getByTestId("gmail-page")).toHaveAttribute("data-view", "inbox");
    expect(syncButton()).toBeEnabled();
    expect(screen.getByTestId("gmail-sync-chip")).toHaveTextContent(/Synced/);
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      "/gmail?view=settings",
    );
    // The review count moved from a header link to the "Needs review" tab.
    const tabs = screen.getByRole("tablist", { name: "Inbox views" });
    expect(within(tabs).getByRole("tab", { name: "All updates" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(within(tabs).getByRole("tab", { name: "Needs review: 1 waiting" })).toBeVisible();
    expect(within(tabs).getByRole("tab", { name: "Job alerts" })).toBeVisible();
    expect(await screen.findByTestId("gmail-last-result")).toHaveTextContent(
      "3 cards moved, 1 message needs your review",
    );
    expect(await screen.findAllByTestId("inbox-row")).toHaveLength(2);
    expect(screen.queryByTestId("gmail-syncing")).not.toBeInTheDocument();
    // One filled button in the view (View application in the open update); nothing to set up.
    expect(
      screen.queryByRole("button", { name: /Connect|Preview matches|Import and/ }),
    ).not.toBeInTheDocument();
    // No demo control on the Inbox itself.
    expect(
      screen.queryByRole("button", { name: "Deliver the next sample emails" }),
    ).not.toBeInTheDocument();
  });

  it("settings: account, origin, last successful sync, next sync and what happened", async () => {
    const { routes } = server(importedStatus({ review_open: 1, data_origin: "fixture" }));
    routes.GET![P.evidence] = { items: [makeEvidence()], total: 1 };
    routes.GET![P.latestSync] = {
      run: makeRun({ id: "old", kind: "gmail_sync", subject: "gmail:1", status: "succeeded" }),
      result: SYNC_RESULT,
    };
    openSettings();
    renderWithProviders(<GmailView />);
    await pageState("imported");

    expect(screen.getByTestId("gmail-page")).toHaveAttribute("data-view", "settings");
    expect(screen.getByRole("heading", { level: 1, name: "Inbox settings" })).toBeVisible();
    expect(syncButton()).toBeEnabled();
    expect(screen.getByTestId("gmail-account")).toHaveTextContent("a•••@example.com");
    expect(screen.getByTestId("gmail-account")).toHaveTextContent("Fixture data");
    expect(screen.getByTestId("gmail-last-success").querySelector("time")).toHaveAttribute(
      "datetime",
      "2026-12-02T07:00:00Z",
    );
    expect(screen.getByTestId("gmail-next-sync").querySelector("time")).toHaveAttribute(
      "datetime",
      "2026-12-02T07:15:00Z",
    );
    expect(screen.getByTestId("gmail-next-sync")).toHaveTextContent("every 15 minutes");
    expect(await screen.findByTestId("gmail-last-result")).toHaveTextContent(
      "3 cards moved, 1 message needs your review",
    );
    expect(await screen.findByTestId("gmail-timeline-entry")).toBeVisible();
    expect(screen.getByRole("button", { name: "Disconnect Gmail" })).toBeEnabled();
    // No demo control for a real mailbox.
    expect(
      screen.queryByRole("button", { name: "Deliver the next sample emails" }),
    ).not.toBeInTheDocument();
  });

  it("syncing: resumes the active run after a refresh; Sync now is disabled", async () => {
    const { routes, api } = server(importedStatus({ syncing: true, active_run_id: "run-live" }));
    const active = makeRun({
      id: "run-live",
      kind: "gmail_sync",
      subject: "gmail:1",
      status: "running",
      progress: ["Checking for new mail…"],
    });
    routes.GET![P.latestSync] = { run: active, result: null };
    routes.GET![P.run] = active;
    renderWithProviders(<GmailView />);
    await pageState("syncing");

    expect(syncButton()).toBeDisabled();
    expect(screen.getByTestId("gmail-sync-chip")).toHaveTextContent("Syncing…");
    const progress = await screen.findByRole("region", { name: "Checking for new mail" });
    expect(progress).toHaveAttribute("data-run-id", "run-live");
    expect(within(progress).getByRole("heading", { name: "Checking for new mail" })).toBeVisible();
    expect(progress).toHaveAttribute("data-run-status", "running");
    // The run that is already working is followed; no second one is started.
    expect(api.to("POST", P.sync)).toHaveLength(0);
  });

  it("a background sync without a run still shows as syncing", async () => {
    server(importedStatus({ syncing: true }));
    renderWithProviders(<GmailView />);
    await pageState("syncing");
    expect(syncButton()).toBeDisabled();
    expect(screen.getByTestId("gmail-sync-chip")).toHaveTextContent("Syncing…");

    openSettings();
    expect(await screen.findByTestId("gmail-syncing")).toBeVisible();
  });

  it("reconnect needed: explains, the primary action is Reconnect, no Sync now", async () => {
    server(
      importedStatus({
        state: "reconnect_needed",
        connected: false,
        reconnect_needed: true,
        next_sync_at: null,
        last_error: {
          code: "gmail_reconnect_needed",
          message: "Google no longer accepts the saved Gmail access. Please reconnect Gmail.",
          at: "2026-12-02T07:05:00Z",
        },
      }),
    );
    renderWithProviders(<GmailView />);
    await pageState("reconnect_needed");
    const notice = screen.getByTestId("gmail-reconnect-needed");
    expect(notice).toHaveTextContent("Gmail needs to be reconnected");
    expect(notice).toHaveTextContent("The scheduled sync has stopped");
    expect(await screen.findByRole("button", { name: "Reconnect Gmail" })).toBeDisabled();
    expect(screen.getByLabelText("From")).toHaveValue("2026-09-03");
    expect(syncButton()).not.toBeInTheDocument();
    expect(screen.getByTestId("gmail-next-sync")).toHaveTextContent("None scheduled");
    expect(screen.getByTestId("gmail-last-error")).toHaveTextContent(
      "Google no longer accepts the saved Gmail access",
    );
    expect(screen.queryByRole("button", { name: "Try the sync again" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disconnect Gmail" })).toBeEnabled();
  });

  it("disconnected: back to not connected; what was kept can still be seen and deleted", async () => {
    const { routes } = server(
      importedStatus({ state: "disconnected", connected: false, next_sync_at: null }),
    );
    routes.GET![P.evidence] = { items: [makeEvidence()], total: 1 };
    renderWithProviders(<GmailView />);
    await pageState("disconnected");
    expect(screen.getByTestId("gmail-not-connected")).toHaveTextContent("Gmail is not connected.");
    expect(await screen.findByRole("button", { name: "Connect Gmail" })).toBeDisabled();
    expect(syncButton()).not.toBeInTheDocument();
    expect(await screen.findByTestId("gmail-timeline-entry")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Disconnect Gmail" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete imported data" })).toBeEnabled();
  });

  it("shows a loading state first and a retry when the status can't be loaded", async () => {
    const { routes } = server(makeStatus());
    routes.GET![P.status] = () => {
      throw apiError(500, { message: "The server had a problem.", retryable: true });
    };
    renderWithProviders(<GmailView />);
    expect(screen.getByRole("status", { name: "Loading the Gmail connection" })).toBeVisible();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the Gmail connection");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("<GmailView> — actions", () => {
  it("Sync now starts one run with an Idempotency-Key and refreshes the page when it ends", async () => {
    const user = userEvent.setup();
    const { routes, api, state } = server(importedStatus());
    const finished = makeRun({
      id: "run-2",
      kind: "gmail_sync",
      subject: "gmail:1",
      status: "succeeded",
      result: SYNC_RESULT,
    });
    routes.POST![P.sync] = () => {
      // The sync is so quick that the first poll already sees it finished.
      routes.GET![P.run] = finished;
      routes.GET![P.latestSync] = { run: finished, result: SYNC_RESULT };
      routes.GET![P.review] = { items: [makeReviewItem()], open_count: 1 };
      routes.GET![P.updates] = makeUpdates([makeReviewUpdate()]);
      state.status = importedStatus({ review_open: 1, last_sync_at: "2026-12-02T08:00:00Z" });
      return makeRun({ id: "run-2", kind: "gmail_sync", subject: "gmail:1", status: "queued" });
    };
    renderWithProviders(<GmailView />);
    await pageState("imported");
    expect(await screen.findByTestId("inbox-empty")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Sync now" }));

    expect(await screen.findByTestId("gmail-last-result")).toHaveTextContent("3 cards moved");
    // The new message waiting for a decision is listed, open, and counted on its tab.
    const row = await screen.findByTestId("inbox-row");
    expect(row).toHaveTextContent("Needs review");
    await user.click(within(row).getByRole("link", { name: "Falkenberg Systems" }));
    expect(await screen.findByTestId("gmail-review-item")).toBeVisible();
    expect(await screen.findByRole("tab", { name: "Needs review: 1 waiting" })).toBeVisible();
    const starts = api.to("POST", P.sync);
    expect(starts).toHaveLength(1);
    expect(String(starts[0]?.init.params?.header?.[IDEMPOTENCY_HEADER] ?? "")).not.toBe("");
    await waitFor(() => expect(screen.getByRole("button", { name: "Sync now" })).toBeEnabled());
  });

  it("?sync=1 (the search palette's Sync Gmail) starts one sync and leaves the address", async () => {
    fakeNavigation.reset("/gmail?sync=1");
    const { routes, api } = server(importedStatus());
    routes.POST![P.sync] = makeRun({ id: "run-4", kind: "gmail_sync", status: "queued" });
    routes.GET![P.run] = makeRun({ id: "run-4", kind: "gmail_sync", status: "running" });
    renderWithProviders(<GmailView />);
    await pageState("imported");

    await waitFor(() => expect(api.to("POST", P.sync)).toHaveLength(1));
    await waitFor(() => expect(fakeNavigation.href()).toBe("/gmail"));
    expect(api.to("POST", P.sync)).toHaveLength(1);
  });

  it("?sync=1 on a mailbox that isn't imported only shows its page", async () => {
    fakeNavigation.reset("/gmail?sync=1");
    const { api } = server(makeStatus());
    renderWithProviders(<GmailView />);
    await pageState("not_connected");
    await waitFor(() => expect(fakeNavigation.href()).toBe("/gmail"));
    expect(api.to("POST", P.sync)).toHaveLength(0);
  });

  it("a failed sync shows the problem with a way out beside it", async () => {
    const user = userEvent.setup();
    const { api, routes } = server(
      importedStatus({
        last_error: {
          code: "gmail_unavailable",
          message: "Gmail didn't respond. Nothing was lost; the sync will continue next time.",
          at: "2026-12-02T07:05:00Z",
        },
      }),
    );
    routes.POST![P.sync] = makeRun({ id: "run-3", kind: "gmail_sync", status: "queued" });
    routes.GET![P.run] = makeRun({ id: "run-3", kind: "gmail_sync", status: "running" });
    renderWithProviders(<GmailView />);
    await pageState("imported");
    const problem = screen.getByTestId("gmail-last-error");
    expect(problem).toHaveTextContent("Gmail didn't respond.");
    await user.click(within(problem).getByRole("button", { name: "Try the sync again" }));
    await waitFor(() => expect(api.to("POST", P.sync)).toHaveLength(1));
  });

  it("import: the stored preview is shown without running it again; importing is the user's choice", async () => {
    const user = userEvent.setup();
    const { routes, api, state } = server(connectedStatus());
    const preview = makePreview({
      rows: [
        makePreviewRow(),
        makePreviewRow({
          message_id: "m002",
          direction: "received",
          subject: "Eingangsbestätigung: Ihre Bewerbung",
          kind_label: "Application receipt",
          proposed_action: "move_card",
          reason: "same email thread, same requisition id NR-2041",
        }),
      ],
      scanned: 4,
    });
    routes.GET![P.preview] = {
      run: makeRun({ id: "p1", kind: "gmail_preview", status: "succeeded", result: preview }),
      preview,
    };
    routes.POST![P.import] = () => {
      state.status = importedStatus();
      routes.GET![P.run] = makeRun({ id: "i1", kind: "gmail_import", status: "succeeded" });
      return makeRun({ id: "i1", kind: "gmail_import", status: "queued" });
    };
    renderWithProviders(<GmailView />);
    await pageState("connected_not_imported");

    const shown = await screen.findByTestId("gmail-preview");
    expect(within(shown).getByRole("heading", { name: "New cards (1)" })).toBeVisible();
    expect(within(shown).getByRole("heading", { name: "Linked to a card (1)" })).toBeVisible();
    expect(within(shown).getByRole("heading", { name: "Needs your review (0)" })).toBeVisible();
    expect(within(shown).getByRole("heading", { name: "Not imported (0)" })).toBeVisible();
    expect(
      within(shown).getByText("Bewerbung als Machine Learning Engineer (m/w/d) – Referenz NR-2041"),
    ).toBeVisible();
    expect(within(shown).getByText(/same requisition id NR-2041/)).toBeVisible();
    expect(within(shown).getByText(/2 more messages matched the search/)).toBeVisible();
    expect(api.to("POST", P.preview)).toHaveLength(0);
    expect(api.to("POST", P.import)).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Preview again" })).toBeEnabled();

    // Switching card creation off shows what that means before anything is imported.
    const createCards = screen.getByRole("checkbox", {
      name: "Create cards for past applications",
    });
    expect(createCards).toBeChecked();
    await user.click(createCards);
    expect(within(shown).getByRole("heading", { name: "New cards (0)" })).toBeVisible();
    expect(within(shown).getByRole("heading", { name: "Needs your review (2)" })).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Import and start syncing" }));
    await pageState("imported");
    const [start] = api.to("POST", P.import);
    expect(start?.init.body).toEqual({ create_cards: false });
    expect(String(start?.init.params?.header?.[IDEMPOTENCY_HEADER] ?? "")).not.toBe("");
  });

  it("preview: saves a changed period and label first, then starts the preview run", async () => {
    const user = userEvent.setup();
    const { routes, api, state } = server(connectedStatus());
    const preview = makePreview({ window_after: "2026-08-01", label_name: "Jobsuche" });
    routes.PUT![P.window] = (init: CallInit) => {
      const body = init.body as { window_after: string; label_id: string };
      state.status = connectedStatus({
        window_after: body.window_after,
        label_id: body.label_id,
        label_name: "Jobsuche",
      });
      return state.status;
    };
    routes.POST![P.preview] = () => {
      const run = makeRun({
        id: "p2",
        kind: "gmail_preview",
        status: "succeeded",
        result: preview,
      });
      routes.GET![P.run] = run;
      routes.GET![P.preview] = { run, preview };
      return makeRun({ id: "p2", kind: "gmail_preview", status: "queued" });
    };
    renderWithProviders(<GmailView />);
    await pageState("connected_not_imported");
    const label = await screen.findByRole("combobox", { name: "Gmail label (optional)" });
    await waitFor(() => expect(within(label).getAllByRole("option")).toHaveLength(3));

    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-08-01" } });
    await user.selectOptions(label, "Label_jobs");
    await user.click(screen.getByRole("button", { name: "Preview matches" }));

    expect(await screen.findByTestId("gmail-preview")).toBeVisible();
    expect(api.to("PUT", P.window)[0]?.init.body).toEqual({
      window_after: "2026-08-01",
      window_before: null,
      label_id: "Label_jobs",
      create_cards: null,
    });
    const [start] = api.to("POST", P.preview);
    expect(String(start?.init.params?.header?.[IDEMPOTENCY_HEADER] ?? "")).not.toBe("");
    expect(api.to("POST", P.import)).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Import and start syncing" })).toBeEnabled();
  });

  it("a period the server refuses is shown under the date and nothing is previewed", async () => {
    const user = userEvent.setup();
    const { routes, api } = server(connectedStatus());
    routes.PUT![P.window] = () => {
      throw apiError(400, {
        code: "invalid_input",
        message: "The end date must be after the start date.",
        fields: { window_before: "The end date must be after the start date." },
      });
    };
    renderWithProviders(<GmailView />);
    await pageState("connected_not_imported");
    fireEvent.change(await screen.findByLabelText("Until (optional)"), {
      target: { value: "2026-09-01" },
    });
    await user.click(screen.getByRole("button", { name: "Preview matches" }));
    expect(await screen.findByText("The end date must be after the start date.")).toBeVisible();
    expect(api.to("POST", P.preview)).toHaveLength(0);
  });

  it("disconnect: explains what stops, offers to delete evidence and created cards, returns to not connected", async () => {
    const user = userEvent.setup();
    const { routes, api, state } = server(importedStatus());
    routes.POST![P.disconnect] = () => {
      state.status = makeStatus({ state: "disconnected", email_masked: "a•••@example.com" });
      return {
        revoked: true,
        tokens_deleted: true,
        data_deleted: {
          evidence_deleted: 9,
          review_items_deleted: 1,
          cards_deleted: 6,
          status: state.status,
        },
        message: "Disconnected. Background sync is off and the saved access is deleted.",
        status: state.status,
      };
    };
    openSettings();
    renderWithProviders(<GmailView />);
    await pageState("imported");

    await user.click(screen.getByRole("button", { name: "Disconnect Gmail" }));
    const dialog = await screen.findByRole("dialog", { name: "Disconnect Gmail?" });
    expect(dialog).toHaveTextContent("The scheduled sync stops");
    expect(dialog).toHaveTextContent("revoked at Google");
    const evidenceBox = within(dialog).getByRole("checkbox", {
      name: "Also delete the imported email evidence",
    });
    const cardsBox = within(dialog).getByRole("checkbox", {
      name: "Also delete the cards that were created from email",
    });
    expect(evidenceBox).not.toBeChecked();
    expect(cardsBox).toBeDisabled();
    expect(api.to("POST", P.disconnect)).toHaveLength(0);
    await user.click(evidenceBox);
    await user.click(cardsBox);
    await user.click(within(dialog).getByRole("button", { name: "Disconnect Gmail" }));

    await pageState("disconnected");
    expect(api.to("POST", P.disconnect)[0]?.init.body).toEqual({
      delete_imported_data: true,
      delete_created_cards: true,
    });
    expect(screen.queryByRole("button", { name: "Sync now" })).not.toBeInTheDocument();
    expect(screen.getByTestId("gmail-not-connected")).toBeVisible();
    const notice = screen.getByTestId("gmail-notice");
    expect(notice).toHaveTextContent("Gmail was disconnected");
    expect(notice).toHaveTextContent("Deleted: 9 stored messages, 1 review item and 6 cards.");
  });

  it("delete imported data is separate from disconnecting and keeps cards unless asked", async () => {
    const user = userEvent.setup();
    const { routes, api, state } = server(importedStatus());
    routes.DELETE![P.data] = () => {
      state.status = connectedStatus();
      return {
        evidence_deleted: 9,
        review_items_deleted: 0,
        cards_deleted: 0,
        status: state.status,
      };
    };
    openSettings();
    renderWithProviders(<GmailView />);
    await pageState("imported");

    await user.click(screen.getByRole("button", { name: "Delete imported data" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete imported data?" });
    expect(dialog).toHaveTextContent("9 stored messages");
    expect(dialog).toHaveTextContent("The mailbox stays connected");
    await user.click(within(dialog).getByRole("button", { name: "Delete imported data" }));

    await pageState("connected_not_imported");
    expect(api.to("DELETE", P.data)[0]?.init.params?.query).toEqual({
      delete_created_cards: false,
    });
    expect(api.to("POST", P.disconnect)).toHaveLength(0);
    expect(screen.getByTestId("gmail-notice")).toHaveTextContent(
      "Deleted: 9 stored messages, 0 review items and 0 cards.",
    );
  });

  it("offline demo: 'Deliver the next sample emails' only for the sample mailbox", async () => {
    const user = userEvent.setup();
    const fixture = { data_origin: "fixture" as const, step: 0, max_step: 2, more_mail: true };
    const { routes, api } = server(
      importedStatus({
        data_origin: "fixture",
        offline_mode: true,
        fixture_available: true,
        fixture,
      }),
      { offline: true },
    );
    routes.POST![P.fixtureAdvance] = { ...fixture, step: 1 };
    openSettings();
    renderWithProviders(<GmailView />);
    await pageState("imported");

    const demo = await screen.findByRole("region", { name: "Demo: sample mailbox" });
    expect(within(demo).getByText("Fixture data")).toBeVisible();
    expect(demo).toHaveTextContent("batch 0 of 2");
    await user.click(within(demo).getByRole("button", { name: "Deliver the next sample emails" }));
    expect(await screen.findByTestId("gmail-fixture-delivered")).toHaveTextContent(
      "Sample emails of batch 1 arrived",
    );
    expect(api.to("POST", P.fixtureAdvance)).toHaveLength(1);
    // Delivering mail does not sync by itself.
    expect(api.to("POST", P.sync)).toHaveLength(0);
  });

  it("shows how the Google sign-in ended (from a fixed list)", async () => {
    server(makeStatus());
    renderWithProviders(
      <GmailView returnOutcome={{ kind: "error", reason: "gmail_scope_mismatch" }} />,
    );
    await pageState("not_connected");
    expect(screen.getByTestId("gmail-return-notice")).toHaveTextContent(
      "Google granted a different access",
    );
  });
});
