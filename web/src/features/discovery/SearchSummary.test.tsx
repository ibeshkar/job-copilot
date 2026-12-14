import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { SearchSummary } from "./SearchSummary";
import { makeSearchPage, makeSourceStatus } from "./testData";

const GREENHOUSE = {
  source_id: "greenhouse:nordlicht",
  source: "greenhouse",
  name: "Nordlicht Mobility (Greenhouse board)",
  coverage: "Only jobs of Nordlicht Mobility (one company's Greenhouse board).",
  attribution: {
    name: "Greenhouse job board",
    url: "https://www.greenhouse.com",
    text: "Job data from the company's public Greenhouse job board.",
  },
};

function sourceRow(sourceId: string): HTMLElement {
  const row = screen
    .getAllByTestId("source-status")
    .find((element) => element.getAttribute("data-source-id") === sourceId);
  if (!row) throw new Error(`no source row ${sourceId}`);
  return row;
}

describe("SearchSummary", () => {
  it("shows the query as read, the origin, each source's last fetch, coverage and credit", () => {
    renderWithProviders(<SearchSummary page={makeSearchPage()} timeZone="UTC" />);

    const summary = screen.getByRole("region", { name: "Search summary" });
    expect(
      within(summary).getByText(/Senior Android Engineer · Berlin or remote in Germany/),
    ).toBeVisible();
    expect(within(summary).getByText(/Title words searched for: android, engineer/)).toBeVisible();
    expect(within(summary).getByText(/Level read from the role: Senior/)).toBeVisible();
    expect(screen.getByTestId("result-origin")).toHaveTextContent("Live");
    expect(screen.queryByTestId("fixture-notice")).toBeNull();
    expect(screen.queryByTestId("partial-notice")).toBeNull();

    expect(screen.getByRole("heading", { name: "Enabled sources (1)" })).toBeVisible();
    const arbeitnow = sourceRow("arbeitnow");
    expect(arbeitnow).toHaveTextContent("Fetched");
    expect(arbeitnow).toHaveTextContent("Last successful fetch: 1 Dec 2026, 18:55");
    expect(arbeitnow.querySelector("time")).toHaveAttribute("datetime", "2026-12-01T18:55:16Z");
    expect(arbeitnow).toHaveTextContent("8 of 16 listings matched");
    expect(arbeitnow).toHaveTextContent("Not a full market search");
    const credit = within(arbeitnow).getByRole("link", { name: /Arbeitnow/ });
    expect(credit).toHaveAttribute("href", "https://www.arbeitnow.com/");
    expect(credit).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(arbeitnow).queryByRole("button")).toBeNull();
  });

  it("labels fixture runs clearly, and mixed runs with both badges", () => {
    const { unmount } = renderWithProviders(
      <SearchSummary page={makeSearchPage({ data_origin: "fixture" })} />,
    );
    expect(screen.getByTestId("result-origin")).toHaveTextContent("Fixture data");
    expect(screen.getByTestId("fixture-notice")).toHaveTextContent(
      "These results come from built-in sample feeds, not from the live job sources.",
    );
    unmount();

    renderWithProviders(<SearchSummary page={makeSearchPage({ data_origin: "mixed" })} />);
    const origin = screen.getByTestId("result-origin");
    expect(origin).toHaveTextContent("Live");
    expect(origin).toHaveTextContent("Fixture data");
  });

  it("partial results: the failed source's error sits beside it, with a retry", async () => {
    const onRetry = vi.fn();
    const page = makeSearchPage({
      partial: true,
      enabled_sources: ["arbeitnow", "greenhouse:nordlicht"],
      sources: [
        makeSourceStatus(),
        makeSourceStatus({
          ...GREENHOUSE,
          status: "failed",
          message: "The job source isn't reachable right now. Please try again later.",
          error: {
            code: "provider_unavailable",
            message: "The job source isn't reachable right now. Please try again later.",
            retryable: true,
            retry_at: null,
          },
          fetched_at: null,
          last_success_at: null,
          fetched_count: 0,
          matched_count: 0,
          data_origin: null,
        }),
      ],
    });
    renderWithProviders(<SearchSummary page={page} onRetry={onRetry} />);

    expect(screen.getByTestId("partial-notice")).toHaveTextContent(
      "Partial results. 1 of 2 sources did not deliver fresh, complete data: Nordlicht Mobility (Greenhouse board).",
    );
    // The healthy source has no error; the failed one carries its own.
    expect(within(sourceRow("arbeitnow")).queryByRole("group")).toBeNull();
    const failed = sourceRow("greenhouse:nordlicht");
    expect(failed).toHaveAttribute("data-problem", "true");
    expect(failed).toHaveTextContent("Failed");
    expect(failed).toHaveTextContent("Last successful fetch: none yet");
    expect(failed).toHaveTextContent("Company-specific coverage.");
    const problem = within(failed).getByRole("group", {
      name: "Problem with Nordlicht Mobility (Greenhouse board)",
    });
    expect(problem).toHaveTextContent("The job source isn't reachable right now.");
    expect(problem).toHaveTextContent("It can be retried now.");

    const retry = within(problem).getByRole("button", {
      name: "Search again to retry Nordlicht Mobility (Greenhouse board)",
    });
    expect(retry).toBeEnabled();
    await userEvent.click(retry);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("rate limit: says when the source can be retried and holds the retry until then", () => {
    // Midday on a fixed day: "in ten minutes" must not cross midnight, where the label adds
    // the date (the test failed when run between 23:50 and 00:00).
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 14, 12, 0) });
    onTestFinished(() => {
      vi.useRealTimers();
    });
    const inTenMinutes = new Date(Date.now() + 10 * 60_000).toISOString();
    const page = makeSearchPage({
      partial: true,
      sources: [
        makeSourceStatus({
          status: "rate_limited",
          from_cache: true,
          message: "Showing cached results from 18:40.",
          error: {
            code: "provider_rate_limited",
            message: "Arbeitnow is limiting requests right now. Showing cached results from 18:40.",
            retryable: true,
            retry_at: inTenMinutes,
          },
          backoff_until: inTenMinutes,
        }),
      ],
    });
    renderWithProviders(<SearchSummary page={page} onRetry={() => {}} />);

    const row = sourceRow("arbeitnow");
    expect(row).toHaveTextContent("Rate limited");
    expect(row).toHaveTextContent("from the cache");
    expect(row).toHaveTextContent("Arbeitnow is limiting requests right now.");
    expect(within(row).getByTestId("retry-info")).toHaveTextContent(
      /It can be retried after \d{2}:\d{2}\./,
    );
    expect(
      within(row).getByRole("button", { name: "Search again to retry Arbeitnow" }),
    ).toBeDisabled();
  });

  it("rate limit that has passed: the retry is available", () => {
    const earlier = new Date(Date.now() - 60_000).toISOString();
    const page = makeSearchPage({
      partial: true,
      sources: [
        makeSourceStatus({
          status: "rate_limited",
          error: {
            code: "provider_rate_limited",
            message: "The job source is limiting requests right now.",
            retryable: true,
            retry_at: earlier,
          },
        }),
      ],
    });
    renderWithProviders(<SearchSummary page={page} onRetry={() => {}} />);
    expect(screen.getByTestId("retry-info")).toHaveTextContent("It can be retried now.");
    expect(screen.getByRole("button", { name: "Search again to retry Arbeitnow" })).toBeEnabled();
  });

  it("an error that retrying cannot fix points to the source setup instead", () => {
    const page = makeSearchPage({
      partial: true,
      sources: [
        makeSourceStatus({
          ...GREENHOUSE,
          status: "failed",
          error: {
            code: "board_not_found",
            message: "Greenhouse has no public job board with this name.",
            retryable: false,
            retry_at: null,
          },
        }),
      ],
    });
    renderWithProviders(<SearchSummary page={page} onRetry={() => {}} />);
    const row = sourceRow("greenhouse:nordlicht");
    expect(row).toHaveTextContent("Greenhouse has no public job board with this name.");
    expect(within(row).queryByRole("button")).toBeNull();
    expect(within(row).getByRole("link", { name: /source setup/ })).toHaveAttribute(
      "href",
      "/jobs/sources",
    );
  });

  it("names the filters a source could not apply instead of pretending", () => {
    const gap =
      "Greenhouse boards have no remote field; a role counts as remote only when its title or location says so.";
    const page = makeSearchPage({
      sources: [
        makeSourceStatus(),
        makeSourceStatus({ ...GREENHOUSE, filter_gaps: [gap] }),
        makeSourceStatus({
          source_id: "saved",
          source: "saved",
          name: "Imported alerts and manual entries",
          fetched_at: null,
          last_success_at: null,
          fetched_count: 12,
          matched_count: 3,
          data_origin: null,
          attribution: null,
          coverage: "Jobs from your imported alert emails and your manual entries.",
          filter_gaps: [
            "Alert emails carry no description, so keywords are checked against the title only.",
          ],
        }),
      ],
    });
    renderWithProviders(<SearchSummary page={page} />);

    expect(within(sourceRow("arbeitnow")).queryByTestId("filter-gaps")).toBeNull();
    expect(within(sourceRow("greenhouse:nordlicht")).getByTestId("filter-gaps")).toHaveTextContent(
      gap,
    );
    const stored = sourceRow("saved");
    expect(stored).toHaveTextContent("3 of 12 stored listings matched");
    expect(stored).toHaveTextContent("keywords are checked against the title only");
    // The stored listings are not a live source: they are not counted as one.
    expect(screen.getByRole("heading", { name: "Enabled sources (2)" })).toBeVisible();
  });

  it("offers the portals as links to open, not as results", () => {
    renderWithProviders(<SearchSummary page={makeSearchPage()} />);
    const portals = screen.getByTestId("portal-links");
    expect(portals).toHaveTextContent("These are links for you to open, not search results");
    const linkedin = within(portals).getByRole("link", { name: /Continue searching on LinkedIn/ });
    expect(linkedin).toHaveAttribute(
      "href",
      "https://www.linkedin.com/jobs/search/?keywords=Senior+Android+Engineer&location=Berlin",
    );
    expect(linkedin).toHaveAttribute("target", "_blank");
    expect(
      within(portals).getByRole("link", { name: /Continue searching on Stepstone/ }),
    ).toBeVisible();
    expect(within(portals).getByRole("link", { name: /Continue searching on XING/ })).toBeVisible();
  });

  it("says so when no live source was enabled", () => {
    renderWithProviders(
      <SearchSummary
        page={makeSearchPage({
          enabled_sources: [],
          sources: [],
          results: [],
          total: 0,
          data_origin: "none",
        })}
      />,
    );
    expect(screen.getByTestId("no-sources")).toHaveTextContent("No live source was enabled");
    expect(screen.getByTestId("result-origin")).toHaveTextContent("No data");
  });
});
