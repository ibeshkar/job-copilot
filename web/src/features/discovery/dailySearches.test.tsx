// Tests of P9 "daily new jobs" in the web app: "Check daily" in the Saved searches panel, the
// New chip, badge and banner on Find jobs (and marking a saved search as looked at), the new
// source cards (Adzuna, the Bundesagentur, daily alerts incl. Indeed) and the run-time label.

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeRun } from "@/test/fixtures";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import { formatRunTime, newJobsLabel } from "./labels";
import { SavedSearchesMenu } from "./SavedSearchesMenu";
import { SearchView, sinceLabel } from "./SearchView";
import { SourcesView } from "./SourcesView";
import { callsTo, serveApi, type FakeCall } from "./testApi";
import { makePortal, makeResult, makeSearchPage, makeSource } from "./testData";
import type { SearchPage, SearchSummary, Source, Sources } from "./types";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

beforeEach(() => fakeNavigation.reset("/jobs"));

function summary(id: number, overrides: Partial<SearchSummary> = {}): SearchSummary {
  const page = makeSearchPage({ search_id: id });
  return {
    id,
    criteria: page.criteria,
    query: `Search ${id}`,
    name: `Saved ${id}`,
    pinned: true,
    total: 3,
    data_origin: "fixture",
    run_count: 1,
    created_at: page.ran_at,
    last_run_at: page.ran_at,
    daily_enabled: false,
    daily_time: "07:00",
    timezone: "Europe/Berlin",
    next_run_at: null,
    last_new_count: 0,
    unseen_count: 0,
    last_viewed_at: null,
    runs: [],
    run_sources: [],
    daily_limit: 5,
    ...overrides,
  };
}

describe("Check daily (Saved searches)", () => {
  function server(initial: SearchSummary[]) {
    let searches = [...initial];
    const calls = serveApi({
      "GET /api/v1/discovery/searches": () => searches,
      "PUT /api/v1/discovery/searches/{search_id}/daily": (call: FakeCall) => {
        const id = call.params?.path?.search_id;
        const body = call.body as { enabled: boolean; daily_time: string | null };
        searches = searches.map((s) =>
          s.id === id
            ? {
                ...s,
                daily_enabled: body.enabled,
                daily_time: body.daily_time ?? s.daily_time,
                next_run_at: body.enabled ? "2026-12-15T06:00:00Z" : null,
              }
            : s,
        );
        return searches.find((s) => s.id === id);
      },
      "POST /api/v1/discovery/searches/{search_id}/run-now": () =>
        makeRun({ id: "run-now-1", kind: "job_search", status: "running" }),
      "GET /api/v1/runs/{run_id}": () =>
        makeRun({
          id: "run-now-1",
          kind: "job_search",
          status: "succeeded",
          result: { search_id: 4, ran: true, new_count: 2, total: 5, status: "ok" },
        }),
    });
    return calls;
  }

  async function openPanel() {
    const trigger = await screen.findByRole("button", { name: /Saved searches/ });
    await userEvent.click(trigger);
    return screen.findByRole("dialog", { name: "Saved searches" });
  }

  it("switches a saved search to daily at its time, shows its last run and runs it now", async () => {
    const calls = server([
      summary(4, {
        unseen_count: 3,
        runs: [{ at: "2026-12-14T06:00:00Z", trigger: "daily", new: 3, total: 9, status: "ok" }],
      }),
    ]);
    renderWithProviders(<SavedSearchesMenu currentSearchId={null} onOpen={vi.fn()} />);
    const panel = await openPanel();
    const row = within(panel).getByTestId("saved-search");
    expect(within(row).getByTestId("last-run")).toHaveTextContent("3 new jobs");
    expect(row).toHaveTextContent("3 new");

    await userEvent.click(within(row).getByRole("switch", { name: "Check daily" }));
    await waitFor(() => expect(callsTo(calls, "PUT", "/daily")).toHaveLength(1));
    expect(callsTo(calls, "PUT", "/daily")[0]?.body).toEqual({
      enabled: true,
      daily_time: "07:00",
    });
    await waitFor(() =>
      expect(within(row).getByRole("switch", { name: "Check daily" })).toBeChecked(),
    );
    expect(row).toHaveTextContent("(Europe/Berlin)");

    // A new time is stored when the field is left.
    const time = within(row).getByLabelText("Time to check Saved 4 each day");
    await userEvent.clear(time);
    await userEvent.type(time, "08:30");
    await userEvent.tab();
    await waitFor(() => expect(callsTo(calls, "PUT", "/daily")).toHaveLength(2));
    expect(callsTo(calls, "PUT", "/daily")[1]?.body).toEqual({
      enabled: true,
      daily_time: "08:30",
    });

    // Run now: a background run with an idempotency key, nothing else changes.
    await userEvent.click(within(row).getByRole("button", { name: "Run Saved 4 now" }));
    await waitFor(() => expect(callsTo(calls, "POST", "/run-now")).toHaveLength(1));
    const header = callsTo(calls, "POST", "/run-now")[0]?.params?.header;
    expect(header?.["Idempotency-Key"]).toEqual(expect.any(String));
  });

  it("explains the limit of five instead of switching a sixth on", async () => {
    const five = [1, 2, 3, 4, 5].map((id) => summary(id, { daily_enabled: true }));
    const calls = server([...five, summary(6)]);
    renderWithProviders(<SavedSearchesMenu currentSearchId={null} onOpen={vi.fn()} />);
    const panel = await openPanel();
    const rows = within(panel).getAllByTestId("saved-search");
    const sixth = rows[5]!;
    expect(within(sixth).getByRole("switch", { name: "Check daily" })).toBeDisabled();
    expect(sixth).toHaveTextContent("At most 5 searches can be checked daily.");
    expect(callsTo(calls, "PUT", "/daily")).toHaveLength(0);
  });

  it("offers no daily check for a search that is not saved", async () => {
    server([summary(7, { pinned: false, name: null })]);
    renderWithProviders(<SavedSearchesMenu currentSearchId={null} onOpen={vi.fn()} />);
    const panel = await openPanel();
    expect(within(panel).queryByRole("switch", { name: "Check daily" })).toBeNull();
  });
});

describe("New jobs on Find jobs", () => {
  function server(page: SearchPage, pinned: boolean) {
    const calls = serveApi({
      "GET /api/v1/discovery/searches": () => [
        summary(page.search_id, { pinned, unseen_count: page.new_count }),
      ],
      "GET /api/v1/discovery/searches/{search_id}": () => page,
      "POST /api/v1/discovery/searches/{search_id}/viewed": () => ({
        search_id: page.search_id,
        last_viewed_at: "2026-12-14T09:00:00Z",
      }),
    });
    return calls;
  }

  const PAGE = makeSearchPage({
    search_id: 4,
    total: 3,
    new_count: 2,
    last_viewed_at: "2026-12-13T08:00:00Z",
    results: [
      { ...makeResult({ id: 41, title: "Android Lead" }), is_new: true },
      { ...makeResult({ id: 42, title: "Kotlin Engineer" }), is_new: true },
      { ...makeResult({ id: 43, title: "Mobile Engineer" }), is_new: false },
    ],
  });

  it("marks new jobs, filters them with the New chip and notes the visit once", async () => {
    fakeNavigation.reset("/jobs?search=4");
    const calls = server(PAGE, true);
    renderWithProviders(<SearchView />);

    const chip = await screen.findByTestId("new-chip");
    expect(chip).toHaveTextContent("New 2");
    expect(chip).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(screen.getAllByTestId("new-badge")).toHaveLength(2));
    const banner = screen.getByTestId("new-banner");
    expect(banner).toHaveTextContent("2 new jobs since");

    // Opening the saved search tells the server, once.
    await waitFor(() => expect(callsTo(calls, "POST", "/viewed")).toHaveLength(1));
    expect(callsTo(calls, "POST", "/viewed")[0]?.params?.path).toEqual({ search_id: 4 });

    await userEvent.click(within(banner).getByRole("button", { name: "Show them" }));
    await waitFor(() => expect(fakeNavigation.href()).toContain("new=1"));
    await waitFor(() => expect(screen.getAllByTestId("result-card")).toHaveLength(2));
    expect(screen.getByTestId("result-count")).toHaveTextContent("3 jobs · 2 shown");
    expect(screen.getByTestId("new-chip")).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(screen.getByRole("button", { name: "Dismiss the new jobs message" }));
    expect(screen.queryByTestId("new-banner")).toBeNull();
    expect(callsTo(calls, "POST", "/viewed")).toHaveLength(1);
  });

  it("shows no New chip and notes nothing for a search that is not saved", async () => {
    fakeNavigation.reset("/jobs?search=4");
    const calls = server({ ...PAGE, new_count: 0 }, false);
    renderWithProviders(<SearchView />);
    await screen.findAllByTestId("result-card");
    expect(screen.queryByTestId("new-chip")).toBeNull();
    expect(screen.queryByTestId("new-badge")).toBeNull();
    expect(screen.queryByTestId("new-banner")).toBeNull();
    expect(callsTo(calls, "POST", "/viewed")).toHaveLength(0);
  });
});

describe("Job sources (P9)", () => {
  function server(options: { adzuna?: Partial<Source>; gmailConnected?: boolean } = {}) {
    const state: Sources = {
      offline_mode: false,
      data_origin: "live",
      sources: [
        makeSource(),
        makeSource({
          id: "adzuna",
          source: "adzuna",
          name: "Adzuna",
          access: "free_key_api",
          configured: false,
          calls_used: 0,
          calls_budget: 900,
          budget_resets_on: "2027-01-01",
          docs_url: "https://developer.adzuna.com/",
          terms_url: "https://developer.adzuna.com/docs/terms_of_service",
          ...options.adzuna,
        }),
        makeSource({
          id: "arbeitsagentur",
          source: "arbeitsagentur",
          name: "Bundesagentur für Arbeit",
          access: "unofficial_api",
          enabled: false,
          off_by_default: true,
          permitted_use: "The terms of use (§2a(3)) forbid robots and unauthorised interfaces.",
          terms_url: "https://www.arbeitsagentur.de/nutzungsbedingungen",
        }),
        makePortal("linkedin"),
        makePortal("stepstone"),
        makePortal("xing"),
        makePortal("indeed", {
          access: "no_public_api",
          alert_settings_url: "https://secure.indeed.com/settings/notifications",
          alert_settings_path: "Settings › Communications settings › Job and company alerts",
          last_alert_at: "2026-12-13T07:10:00Z",
          alert_listing_count: 4,
        }),
      ],
      greenhouse: {
        docs_url: "https://docs.greenhouse.io/job-board.html",
        coverage: "One company per board.",
        token_pattern: "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
        token_hint: "The company's name in its Greenhouse careers link.",
        fixture_boards: [],
      },
    };
    const patch = (id: string, enabled: boolean): Source => {
      state.sources = state.sources.map((s) => (s.id === id ? { ...s, enabled } : s));
      return state.sources.find((s) => s.id === id) as Source;
    };
    return serveApi({
      "GET /api/v1/discovery/sources": () => ({ ...state }),
      "GET /api/v1/auth/status": () => ({ registration_open: false, offline_mode: false }),
      "GET /api/v1/discovery/searches": () => [],
      "GET /api/v1/gmail/status": () => ({ connected: options.gmailConnected ?? false }),
      "POST /api/v1/discovery/portal-links": () => makeSearchPage().portal_links,
      "PATCH /api/v1/discovery/sources/adzuna": (call: FakeCall) =>
        patch("adzuna", (call.body as { enabled: boolean }).enabled),
      "PATCH /api/v1/discovery/sources/arbeitsagentur": (call: FakeCall) =>
        patch("arbeitsagentur", (call.body as { enabled: boolean }).enabled),
    });
  }

  it("Adzuna without a key says “Not configured” and how the operator sets it up", async () => {
    server();
    renderWithProviders(<SourcesView />);
    const card = await screen.findByTestId("source-adzuna");
    expect(within(card).getByTestId("adzuna-configured")).toHaveTextContent("Not configured");
    expect(within(card).getByTestId("adzuna-setup")).toHaveTextContent("ADZUNA_APP_KEY");
    expect(within(card).queryByTestId("adzuna-budget")).toBeNull();
    expect(within(card).getByTestId("access-badge")).toHaveTextContent(
      "Official API with a free key",
    );
  });

  it("Adzuna with a key shows the calls used of the monthly budget", async () => {
    server({ adzuna: { configured: true, calls_used: 900, calls_budget: 900 } });
    renderWithProviders(<SourcesView />);
    const card = await screen.findByTestId("source-adzuna");
    expect(within(card).getByTestId("adzuna-configured")).toHaveTextContent("Key configured");
    const budget = within(card).getByTestId("adzuna-budget");
    expect(budget).toHaveTextContent("900 of 900 calls used this month");
    expect(budget).toHaveTextContent("1 Jan 2027");
    expect(budget).toHaveTextContent("Monthly limit reached");
  });

  it("the Bundesagentur is off by default, says why, and switches on by choice", async () => {
    const calls = server();
    renderWithProviders(<SourcesView />);
    const card = await screen.findByTestId("source-arbeitsagentur");
    expect(within(card).getByTestId("off-by-default")).toHaveTextContent("Off by default");
    expect(within(card).getByTestId("arbeitsagentur-terms")).toHaveTextContent("§2a(3)");
    const toggle = within(card).getByRole("switch", {
      name: /Search the Bundesagentur's Jobsuche/,
    });
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    await waitFor(() => expect(callsTo(calls, "PATCH", "/arbeitsagentur")).toHaveLength(1));
    expect(callsTo(calls, "PATCH", "/arbeitsagentur")[0]?.body).toEqual({ enabled: true });
    await waitFor(() => expect(toggle).toBeChecked());
  });

  it("daily portal alerts: four portals incl. Indeed, a guide, settings and the last alert", async () => {
    server();
    renderWithProviders(<SourcesView />);
    expect(
      await screen.findByRole("heading", { name: "Daily alerts from job portals" }),
    ).toBeVisible();
    for (const id of ["linkedin", "stepstone", "xing", "indeed"]) {
      const card = screen.getByTestId(`source-${id}`);
      expect(within(card).getByRole("switch")).not.toBeChecked();
      expect(within(card).getByTestId("alert-guide")).toHaveTextContent("save the search");
    }
    const indeed = screen.getByTestId("source-indeed");
    expect(
      within(indeed).getByRole("link", { name: /Open Indeed's alert settings/ }),
    ).toHaveAttribute("href", "https://secure.indeed.com/settings/notifications");
    expect(indeed).toHaveTextContent("Job and company alerts");
    expect(within(indeed).getByTestId("alert-state")).toHaveTextContent("Last alert email:");
    expect(
      within(screen.getByTestId("source-linkedin")).getByTestId("alert-state"),
    ).toHaveTextContent("No alert email imported yet.");
    // Indeed gets no "continue searching" link from the server: the card says so plainly.
    await waitFor(() =>
      expect(within(indeed).getByTestId("portal-link")).toHaveTextContent(
        "Indeed has no link here to continue your search",
      ),
    );
    // Gmail is not connected: the section says why nothing is imported and where to fix it.
    const note = await screen.findByTestId("gmail-not-connected");
    expect(within(note).getByRole("link", { name: "Set up Gmail in Inbox" })).toHaveAttribute(
      "href",
      "/gmail",
    );
  });

  it("says nothing about Gmail when it is connected", async () => {
    server({ gmailConnected: true });
    renderWithProviders(<SourcesView />);
    await screen.findByTestId("source-indeed");
    await waitFor(() => expect(screen.queryByTestId("gmail-not-connected")).toBeNull());
  });
});

describe("labels for daily searches", () => {
  it("says when a run was or will be, in the user's zone", () => {
    const now = Date.parse("2026-12-14T10:00:00Z");
    expect(formatRunTime("2026-12-14T06:00:00Z", "Europe/Berlin", now)).toBe("today 07:00");
    expect(formatRunTime("2026-12-15T06:00:00Z", "Europe/Berlin", now)).toBe("tomorrow 07:00");
    expect(formatRunTime("2026-12-14T18:00:00Z", "Pacific/Auckland", now)).toBe("tomorrow 07:00");
    expect(formatRunTime(null, "Europe/Berlin", now)).toBeNull();
    expect(newJobsLabel(1)).toBe("1 new job");
    expect(newJobsLabel(12)).toBe("12 new jobs");
  });

  it("says since when jobs are new", () => {
    const now = Date.parse("2026-12-14T10:00:00Z");
    expect(sinceLabel("2026-12-13T08:00:00Z", now)).toBe("since yesterday");
    expect(sinceLabel("2026-12-14T08:00:00Z", now)).toBe("since your last visit");
    expect(sinceLabel(null, now)).toBe("since your last visit");
    expect(sinceLabel("2026-12-01T08:00:00Z", now)).toBe("since 1 Dec 2026");
  });
});
