import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { runStorageKey } from "@/hooks";
import { makeRun } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { SEARCH_RUN_SUBJECT } from "./api";
import { SearchView } from "./SearchView";
import { makeResult, makeSearchPage } from "./testData";
import { callsTo, serveApi, type FakeCall } from "./testApi";
import type { SearchPage, SearchSummary } from "./types";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/jobs",
}));

const EXAMPLE = makeSearchPage().criteria;

function summaryOf(page: SearchPage): SearchSummary {
  return {
    id: page.search_id,
    criteria: page.criteria,
    query: page.query,
    total: page.total,
    data_origin: page.data_origin,
    run_count: 1,
    created_at: page.ran_at,
    last_run_at: page.ran_at,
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
      searches.unshift({ ...found, criteria: { ...found.criteria, ...body.criteria } });
      return makeRun({
        id: "run-search-1",
        kind: "job_search",
        subject: "discovery:search:abc",
        status: "running",
      });
    },
    // The fixture search has finished before the first poll.
    "GET /api/v1/runs/{run_id}": () =>
      makeRun({
        id: "run-search-1",
        kind: "job_search",
        status: "succeeded",
        progress: ["Asking Arbeitnow for its newest ads…", "Matching and de-duplicating…"],
        result: found,
        finished_at: "2026-12-01T18:55:17Z",
      }),
  });
  return { calls };
}

describe("SearchView", () => {
  it("an empty page makes the first action obvious and starts nothing by itself", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);

    expect(await screen.findByRole("heading", { name: "No search yet" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Search jobs" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Use the example search" })).toBeVisible();
    expect(screen.queryByTestId("search-summary")).toBeNull();
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("fills the example, keeps every field editable, and starts one run per click", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);
    await screen.findByRole("heading", { name: "No search yet" });

    await userEvent.click(screen.getByRole("button", { name: "Use the example" }));
    const role = screen.getByRole("textbox", { name: "Role or job title" });
    await waitFor(() => expect(role).toHaveValue("Senior Android Engineer"));
    expect(screen.getByRole("textbox", { name: "Locations" })).toHaveValue("Berlin");
    expect(screen.getByRole("textbox", { name: "Or remote within" })).toHaveValue("Germany");
    expect(screen.getByRole("textbox", { name: "Keywords (any of these)" })).toHaveValue(
      "Kotlin, Jetpack Compose",
    );
    // Filling the example searched nothing.
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);

    // Everything stays editable.
    await userEvent.type(screen.getByRole("textbox", { name: "Locations" }), ", Hamburg");
    await userEvent.click(screen.getByRole("checkbox", { name: "Remote" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Posting language" }), "en");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Posted within" }), "14");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Seniority" }), "senior");

    await userEvent.click(screen.getByRole("button", { name: "Search jobs" }));

    await waitFor(() => expect(callsTo(calls, "POST", "/searches")).toHaveLength(1));
    const start = callsTo(calls, "POST", "/searches")[0];
    expect(start?.params?.header?.["Idempotency-Key"]).toEqual(expect.stringMatching(/.{8,}/));
    expect(start?.body).toEqual({
      page_size: 20,
      criteria: {
        ...EXAMPLE,
        locations: ["Berlin", "Hamburg"],
        work_modes: ["remote"],
        language: "en",
        posted_within_days: 14,
        seniority: "senior",
      },
    });

    // The run is followed, and the page then shows the stored result from the server.
    const summary = await screen.findByTestId("search-summary");
    expect(within(summary).getByTestId("result-origin")).toHaveTextContent("Fixture data");
    expect(await screen.findByRole("article", { name: "Kotlin Engineer" })).toBeVisible();
    expect(callsTo(calls, "GET", "/runs/{run_id}").length).toBeGreaterThan(0);
    expect(callsTo(calls, "GET", "/searches/{search_id}").at(-1)?.params?.path).toEqual({
      search_id: 5,
    });
    expect(window.sessionStorage.getItem(runStorageKey(SEARCH_RUN_SUBJECT))).toBe("run-search-1");
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(1);
  });

  it("reopening the page shows the latest search again without starting one", async () => {
    const latest = makeSearchPage({ search_id: 3 });
    const older = makeSearchPage({
      search_id: 2,
      query: "QA Engineer",
      criteria: { ...EXAMPLE, role: "QA Engineer" },
    });
    const { calls } = fakeServer([latest, older]);
    renderWithProviders(<SearchView />);

    const summary = await screen.findByTestId("search-summary");
    expect(summary).toHaveTextContent("Senior Android Engineer · Berlin or remote in Germany");
    expect(screen.getByRole("textbox", { name: "Role or job title" })).toHaveValue(
      "Senior Android Engineer",
    );
    expect(
      await screen.findByRole("article", { name: "Senior Android Engineer (m/w/d)" }),
    ).toBeVisible();
    expect(screen.getByTestId("result-count")).toHaveTextContent("1 result");
    expect(callsTo(calls, "GET", "/searches/{search_id}")[0]?.params?.path).toEqual({
      search_id: 3,
    });
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
    expect(callsTo(calls, "GET", "/runs/")).toHaveLength(0);

    // An earlier search can be shown again, also without searching.
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Search shown" }), "2");
    await waitFor(() =>
      expect(screen.getByTestId("search-summary")).toHaveTextContent("QA Engineer"),
    );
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
    expect(screen.getByRole("button", { name: "Search jobs" })).toBeDisabled();
    expect(screen.queryByRole("heading", { name: "No search yet" })).toBeNull();
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("asks the server for further pages of the stored result", async () => {
    const many = makeSearchPage({ search_id: 3, total: 45, pages: 3 });
    const { calls } = fakeServer([many]);
    renderWithProviders(<SearchView />);
    await screen.findByTestId("search-summary");
    expect(screen.getByTestId("result-count")).toHaveTextContent("45 results · page 1 of 3");

    await userEvent.click(screen.getByRole("button", { name: "Page 2" }));
    await waitFor(() =>
      expect(callsTo(calls, "GET", "/searches/{search_id}").at(-1)?.params?.query).toEqual({
        page: 2,
        page_size: 20,
      }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("result-count")).toHaveTextContent("page 2 of 3"),
    );
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });

  it("shows a problem at its field and sends nothing", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SearchView />);
    await screen.findByRole("heading", { name: "No search yet" });
    const keywords = screen.getByRole("textbox", { name: "Keywords (any of these)" });
    await userEvent.click(keywords);
    await userEvent.paste("a,b,c,d,e,f,g,h,i,j,k");
    await userEvent.click(screen.getByRole("button", { name: "Search jobs" }));
    expect(await screen.findByText("Enter at most 10 keywords.")).toBeVisible();
    expect(keywords).toHaveAccessibleDescription(/Enter at most 10 keywords\./);
    expect(callsTo(calls, "POST", "/searches")).toHaveLength(0);
  });
});
