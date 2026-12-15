import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { runStorageKey } from "@/hooks";
import { makeRun } from "@/test/fixtures";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import { SEARCH_RUN_SUBJECT } from "./api";
import { sameCriteria, SearchView, sortResults, sourceChoices } from "./SearchView";
import { callsTo, serveApi, type FakeCall } from "./testApi";
import { makeResult, makeSearchPage } from "./testData";
import type { SearchPage, SearchSummary } from "./types";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

const EXAMPLE = makeSearchPage().criteria;

function summaryOf(page: SearchPage): SearchSummary {
  return {
    id: page.search_id,
    criteria: page.criteria,
    query: page.query,
    name: null,
    pinned: false,
    total: page.total,
    data_origin: page.data_origin,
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
  };
}

/** A server with the given stored searches; a new search becomes search 5. */
function fakeServer(stored: SearchPage[] = []) {
  const searches = [...stored];
  const found = makeSearchPage({
    search_id: 5,
    data_origin: "fixture",
    results: [makeResult({ id: 51, title: "Kotlin Engineer", company: "Tidewater Labs" })],
  });
  let runs = 0;
  const calls = serveApi({
    "GET /api/v1/discovery/searches": () => searches.map(summaryOf),
    "GET /api/v1/discovery/searches/{search_id}": (call: FakeCall) => {
      const page = searches.find((search) => search.search_id === call.params?.path?.search_id);
      if (!page) throw new Error("unknown search");
      return { ...page, page: Number(call.params?.query?.page ?? 1) };
    },
    "GET /api/v1/discovery/example-search": () => ({
      criteria: EXAMPLE,
      query: makeSearchPage().query,
    }),
    "POST /api/v1/discovery/searches": (call: FakeCall) => {
      const body = call.body as { criteria: SearchPage["criteria"] };
      runs += 1;
      searches.unshift({ ...found, criteria: { ...found.criteria, ...body.criteria } });
      return makeRun({
        id: `run-search-${runs}`,
        kind: "job_search",
        subject: "discovery:search:abc",
        status: "running",
      });
    },
    // The fixture search has finished before the first poll.
    "GET /api/v1/runs/{run_id}": (call: FakeCall) =>
      makeRun({
        id: String(call.params?.path?.run_id),
        kind: "job_search",
        status: "succeeded",
        progress: ["Asking Arbeitnow for its newest ads…", "Matching and de-duplicating…"],
        result: found,
        finished_at: "2026-12-01T18:55:17Z",
      }),
    "GET /api/v1/discovery/listings/{listing_id}": (call: FakeCall) => ({
      ...found.results[0]!.listing,
      id: call.params?.path?.listing_id,
      description: "Full text of the role.",
    }),
    "GET /api/v1/discovery/listings/{listing_id}/skills-check": (call: FakeCall) => ({
      listing_id: call.params?.path?.listing_id,
      method: "lexical",
      has_documents: true,
      chunks_indexed: 3,
      skills: [],
      note: "Word match against your documents. The full fit analysis checks evidence.",
    }),
  });
  return { calls };
}

async function openMenu(name: RegExp | string) {
  await userEvent.click(screen.getByRole("button", { name }));
  return screen.findByRole("dialog");
}

async function closeMenu() {
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
}

beforeEach(() => fakeNavigation.reset("/jobs"));

describe("SearchView", () => {
  it("an empty page makes the first action obvious and starts nothing by itself", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);

    expect(await screen.findByRole("heading", { name: "No search yet" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Search" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Use the example search" })).toBeVisible();
    expect(screen.queryByTestId("search-status")).toBeNull();
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("fills the example, keeps every criterion editable, and starts one run per click", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);
    await screen.findByRole("heading", { name: "No search yet" });

    await userEvent.click(screen.getByRole("button", { name: "Use the example search" }));
    const role = screen.getByRole("textbox", { name: "Role or job title" });
    await waitFor(() => expect(role).toHaveValue("Senior Android Engineer"));
    expect(screen.getByRole("textbox", { name: "Locations" })).toHaveValue("Berlin");
    // Filling the example searched nothing.
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);

    // The advanced criteria are in "More filters"; everything stays editable.
    const more = await openMenu(/^More filters/);
    expect(within(more).getByRole("textbox", { name: "Keywords (any of these)" })).toHaveValue(
      "Kotlin, Jetpack Compose",
    );
    expect(within(more).getByRole("combobox", { name: "Posting language" })).toHaveValue("");
    await closeMenu();
    await userEvent.type(screen.getByRole("textbox", { name: "Locations" }), ", Hamburg");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => expect(callsTo(calls, "POST", "/searches")).toHaveLength(1));
    const start = callsTo(calls, "POST", "/searches")[0];
    expect(start?.params?.header?.["Idempotency-Key"]).toEqual(expect.stringMatching(/.{8,}/));
    expect(start?.body).toEqual({
      page_size: 50,
      criteria: { ...EXAMPLE, locations: ["Berlin", "Hamburg"] },
    });

    // The run is followed; the address names the new search; its stored result is shown.
    await waitFor(() => expect(fakeNavigation.href()).toBe("/jobs?search=5"));
    expect(await screen.findByRole("link", { name: "Kotlin Engineer" })).toBeVisible();
    expect(screen.getByTestId("result-count")).toHaveTextContent("1 job");
    expect(within(screen.getByTestId("search-status")).getByText("Fixture data")).toBeVisible();
    expect(callsTo(calls, "GET", "/runs/{run_id}").length).toBeGreaterThan(0);
    expect(window.sessionStorage.getItem(runStorageKey(SEARCH_RUN_SUBJECT))).toBe("run-search-1");
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(1);
  });

  it("a criteria menu searches again when it closes, and only if something changed", async () => {
    const { calls } = fakeServer([makeSearchPage({ search_id: 3 })]);
    renderWithProviders(<SearchView />);
    await screen.findByTestId("search-status");

    await openMenu(/^Experience/);
    await closeMenu();
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0); // nothing changed

    const remote = await openMenu(/^Remote & hybrid/);
    await userEvent.click(within(remote).getByRole("checkbox", { name: "Remote" }));
    await userEvent.click(within(remote).getByRole("checkbox", { name: "Hybrid" }));
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0); // not one search per tick
    await closeMenu();

    // One search for the whole change, once the panel closed.
    await waitFor(() => expect(callsTo(calls, "POST", "/searches")).toHaveLength(1));
    expect(callsTo(calls, "POST", "/searches")[0]?.body).toEqual({
      page_size: 50,
      criteria: { ...EXAMPLE, work_modes: ["remote", "hybrid"] },
    });
    await waitFor(() => expect(fakeNavigation.href()).toBe("/jobs?search=5"));

    // The next change builds on the new search's criteria.
    const posted = await openMenu(/^Date posted/);
    await userEvent.click(within(posted).getByRole("radio", { name: "Last 14 days" }));
    await closeMenu();
    await waitFor(() => expect(callsTo(calls, "POST", "/searches")).toHaveLength(2));
    expect(callsTo(calls, "POST", "/searches")[1]?.body).toEqual({
      page_size: 50,
      criteria: { ...EXAMPLE, work_modes: ["remote", "hybrid"], posted_within_days: 14 },
    });
  });

  it("reopening the page shows the latest search again without starting one", async () => {
    const latest = makeSearchPage({ search_id: 3 });
    const older = makeSearchPage({
      search_id: 2,
      query: "QA Engineer",
      criteria: { ...EXAMPLE, role: "QA Engineer" },
      results: [makeResult({ id: 21, title: "QA Engineer (m/w/d)" })],
    });
    const { calls } = fakeServer([latest, older]);
    renderWithProviders(<SearchView />);

    expect(
      await screen.findByRole("link", { name: "Senior Android Engineer (m/w/d)" }),
    ).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Role or job title" })).toHaveValue(
      "Senior Android Engineer",
    );
    expect(screen.getByTestId("result-count")).toHaveTextContent("1 job");
    expect(callsTo(calls, "GET", "/searches/{search_id}")[0]?.params?.path).toEqual({
      search_id: 3,
    });
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
    expect(callsTo(calls, "GET", "/runs/")).toHaveLength(0);

    // The full search details fold out: the query as read, every source.
    await userEvent.click(screen.getByRole("button", { name: "Search details" }));
    expect(screen.getByTestId("search-summary")).toHaveTextContent(
      "Senior Android Engineer · Berlin or remote in Germany",
    );

    // An earlier search (Saved searches puts it in the address) is shown, also without searching.
    fakeNavigation.router.replace("/jobs?search=2");
    expect(await screen.findByRole("link", { name: "QA Engineer (m/w/d)" })).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Role or job title" })).toHaveValue("QA Engineer");
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("a refresh during a search follows the same run instead of starting another", async () => {
    window.sessionStorage.setItem(runStorageKey(SEARCH_RUN_SUBJECT), "run-search-1");
    const { calls } = fakeServer();
    serveApi({
      "GET /api/v1/discovery/searches": () => [],
      "GET /api/v1/runs/{run_id}": () =>
        makeRun({
          id: "run-search-1",
          kind: "job_search",
          status: "running",
          progress: ["Asking Arbeitnow for its newest ads…"],
        }),
    });
    renderWithProviders(<SearchView />);

    const progress = await screen.findByRole("region", { name: "Searching job sources" });
    expect(progress).toHaveAttribute("data-run-id", "run-search-1");
    expect(progress).toHaveTextContent("Asking Arbeitnow for its newest ads");
    expect(screen.getByRole("button", { name: "Search" })).toBeDisabled();
    expect(screen.queryByRole("heading", { name: "No search yet" })).toBeNull();
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("reads every page of the stored result, so the count and the list cover all of it", async () => {
    const many = makeSearchPage({
      search_id: 3,
      total: 60,
      pages: 2,
      page_size: 50,
      results: [makeResult({ id: 31, title: "Android Engineer" })],
    });
    const { calls } = fakeServer([many]);
    renderWithProviders(<SearchView />);

    await waitFor(() => expect(screen.getAllByTestId("result-card")).toHaveLength(2));
    expect(screen.getByTestId("result-count")).toHaveTextContent("60 jobs");
    expect(callsTo(calls, "GET", "/searches/{search_id}").map((c) => c.params?.query)).toEqual([
      { page: 1, page_size: 50 },
      { page: 2, page_size: 50 },
    ]);
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("sorts newest first and narrows to sources without searching again", async () => {
    const page = makeSearchPage({
      search_id: 3,
      total: 3,
      results: [
        makeResult({
          id: 1,
          title: "Best",
          provider: "arbeitnow",
          posted_at: "2026-11-20T10:00:00Z",
        }),
        makeResult({
          id: 2,
          title: "Newest",
          provider: "linkedin",
          source_kind: "imported_alert",
          posted_at: "2026-12-01T10:00:00Z",
        }),
        makeResult({
          id: 3,
          title: "Middle",
          provider: "arbeitnow",
          posted_at: "2026-11-25T10:00:00Z",
        }),
      ],
    });
    const { calls } = fakeServer([page]);
    renderWithProviders(<SearchView />);
    const titles = () =>
      screen
        .getAllByTestId("result-card")
        .map((card) => within(card).getByRole("link").textContent);
    await waitFor(() => expect(titles()).toEqual(["Best", "Newest", "Middle"]));
    expect(screen.getByText("LinkedIn alert", { exact: false })).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Sort results: Best match" }));
    await userEvent.click(await screen.findByRole("radio", { name: "Newest" }));
    expect(titles()).toEqual(["Newest", "Middle", "Best"]);

    const sources = await openMenu("All sources");
    expect(within(sources).getByRole("checkbox", { name: "Arbeitnow (2)" })).toBeChecked();
    await userEvent.click(within(sources).getByRole("checkbox", { name: "LinkedIn (1)" }));
    await closeMenu();
    expect(titles()).toEqual(["Middle", "Best"]);
    expect(screen.getByTestId("result-count")).toHaveTextContent("3 jobs · 2 shown");
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("opening a result puts it in the address and shows it; Back returns to the list", async () => {
    fakeServer([
      makeSearchPage({
        search_id: 3,
        results: [makeResult({ id: 31, title: "Android Engineer", company: "Kontor Bank" })],
      }),
    ]);
    renderWithProviders(<SearchView />);

    await userEvent.click(await screen.findByRole("link", { name: "Android Engineer" }));
    expect(fakeNavigation.href()).toBe("/jobs?listing=31");
    const detail = await screen.findByRole("article", { name: "Android Engineer" });
    expect(
      within(detail).getByRole("heading", { level: 2, name: "Android Engineer" }),
    ).toBeVisible();
    expect(await within(detail).findByText("Full text of the role.")).toBeVisible();
    // A narrow screen shows one pane at a time.
    expect(document.querySelector('section[aria-label="Search results"]')).not.toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Back to results" }));
    expect(fakeNavigation.href()).toBe("/jobs");
    await waitFor(() =>
      expect(screen.getByRole("link", { name: "Android Engineer" })).toHaveFocus(),
    );
  });

  it("shows a problem with a filter under the bar and sends nothing", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);
    await screen.findByRole("heading", { name: "No search yet" });
    const more = await openMenu(/^More filters/);
    const keywords = within(more).getByRole("textbox", { name: "Keywords (any of these)" });
    await userEvent.click(keywords);
    await userEvent.paste("a,b,c,d,e,f,g,h,i,j,k");
    await closeMenu();
    await userEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(await screen.findByTestId("filter-problems")).toHaveTextContent(
      "More filters: Enter at most 10 keywords.",
    );
    const reopened = await openMenu(/^More filters/);
    expect(
      within(reopened).getByRole("textbox", { name: "Keywords (any of these)" }),
    ).toHaveAccessibleDescription(/Enter at most 10 keywords\./);
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });
});

describe("result order and sources", () => {
  const results = [
    makeResult({
      id: 1,
      provider: "arbeitnow",
      posted_at: null,
      first_seen_at: "2026-12-02T00:00:00Z",
    }),
    makeResult({ id: 2, provider: "xing", posted_at: "2026-12-03T00:00:00Z" }),
    makeResult({ id: 3, provider: "arbeitnow", posted_at: "2026-11-01T00:00:00Z" }),
  ];

  it("best match keeps the server's order; newest uses the posting date, else first seen", () => {
    expect(sortResults(results, "best").map((r) => r.listing.id)).toEqual([1, 2, 3]);
    expect(sortResults(results, "newest").map((r) => r.listing.id)).toEqual([2, 1, 3]);
  });

  it("counts results per source, most first", () => {
    expect(sourceChoices(results)).toEqual([
      { value: "arbeitnow", label: "Arbeitnow", count: 2 },
      { value: "xing", label: "XING", count: 1 },
    ]);
  });
});

describe("sameCriteria", () => {
  it("ignores empty fields the form doesn't have, and the order of keys", () => {
    const criteria = makeSearchPage().criteria;
    expect(sameCriteria(criteria, { ...criteria, radius_km: null })).toBe(true);
    const reordered = Object.fromEntries(Object.entries(criteria).reverse()) as typeof criteria;
    expect(sameCriteria(criteria, reordered)).toBe(true);
    expect(sameCriteria(criteria, { ...criteria, radius_km: 25 })).toBe(false);
    expect(sameCriteria(criteria, { ...criteria, role: "Kotlin Engineer" })).toBe(false);
  });
});
