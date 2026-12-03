import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ENTGELTATLAS_URL, SalaryPanel } from "./SidePanels";
import { JOB_ID, PATHS, renderSignedIn, serveApi } from "./testing";
import type { SalaryState } from "./types";

type Estimate = NonNullable<SalaryState["estimate"]>;
type Point = NonNullable<SalaryState["used_sources"]>[number];

interface PointOptions extends Partial<Omit<Point, "point">> {
  amount?: number;
  role?: string;
  location?: string;
  url?: string;
}

function point(options: PointOptions): Point {
  const {
    amount = 60000,
    role = "Junior AI Engineer",
    location = "Berlin",
    url,
    ...rest
  } = options;
  return {
    point: {
      amount,
      basis: "gross",
      currency: "EUR",
      location,
      period: "yearly",
      role,
      source_url: url ?? `https://salaries.example.com/${amount}`,
    },
    source_title: "Salary survey",
    yearly_gross: amount,
    relevant: false,
    from_posting: false,
    dropped_reason: null,
    ...rest,
  };
}

function estimate(overrides: Partial<Estimate> = {}): Estimate {
  return {
    status: "ok",
    currency: "EUR",
    low: 55000,
    typical: 60000,
    high: 65000,
    confidence: "medium",
    posting_salary: null,
    data_points: [],
    queries: ["Junior AI Engineer salary Berlin", "Junior AI Engineer Gehalt"],
    expectation: null,
    expectation_position: "unknown",
    explanation: null,
    estimated_at: "2026-12-02T08:00:00Z",
    ...overrides,
  };
}

function show(state: Partial<SalaryState>) {
  serveApi({
    [`GET ${PATHS.salary}`]: () => ({
      available: true,
      disclaimer: "Estimate only, not financial advice.",
      estimate: null,
      latest_run: null,
      used_sources: [],
      dropped_sources: [],
      ...state,
    }),
  });
  renderSignedIn(<SalaryPanel jobId={JOB_ID} />);
}

describe("SalaryPanel — not enough data", () => {
  const used = [point({ amount: 58000, relevant: true })];
  const dropped = [point({ amount: 900, dropped_reason: "number not found in the source" })];

  it("says how many figures were usable, that the posting has no salary, and what to do", async () => {
    show({
      estimate: estimate({
        status: "not_enough_data",
        low: null,
        typical: null,
        high: null,
        confidence: null,
        data_points: [...used, ...dropped],
      }),
      used_sources: used,
      dropped_sources: dropped,
    });
    const card = await screen.findByTestId("salary-estimate");
    expect(card).toHaveAttribute("data-status", "not_enough_data");
    expect(within(card).getByText("Not enough data for an estimate")).toBeInTheDocument();
    expect(within(card).getByTestId("salary-not-enough")).toHaveTextContent(
      "I found 1 usable salary figure and the posting doesn't state a salary, so no range is shown rather than a guess.",
    );
    expect(card).toHaveTextContent("Try “Refresh the estimate” later");
    expect(card).toHaveTextContent("ask the recruiter for the salary band");
    const atlas = within(card).getByRole("link", { name: /Entgeltatlas/ });
    expect(atlas).toHaveAttribute("href", ENTGELTATLAS_URL);
    expect(atlas).toHaveAttribute("rel", "noopener noreferrer");
    expect(atlas).toHaveAttribute("target", "_blank");

    // The sources, the searches, the date and the disclaimer are shown here too.
    expect(within(card).getAllByTestId("salary-source")).toHaveLength(1);
    expect(within(card).getByTestId("salary-source-dropped")).toHaveTextContent(
      "not used: number not found in the source",
    );
    expect(within(card).getByTestId("salary-queries")).toHaveTextContent(
      "Searched for: “Junior AI Engineer salary Berlin” · “Junior AI Engineer Gehalt”",
    );
    expect(card).toHaveTextContent(/Checked .*2026.*Estimate only, not financial advice\./);
    expect(within(card).queryByTestId("salary-method")).not.toBeInTheDocument();
  });

  it("says when the posting states a salary that couldn't be read", async () => {
    show({
      estimate: estimate({
        status: "not_enough_data",
        low: null,
        typical: null,
        high: null,
        posting_salary: "competitive <b>package</b>",
      }),
    });
    expect(await screen.findByTestId("salary-not-enough")).toHaveTextContent(
      "I found 0 usable salary figures and the posting's salary (“competitive <b>package</b>”) couldn't be read",
    );
    expect(screen.getByTestId("salary-estimate").querySelector("b")).toBeNull();
  });
});

describe("SalaryPanel — an estimate", () => {
  it("shows the data points, role and place per source, the relevance marker and the method", async () => {
    const relevant = point({ amount: 62000, relevant: true });
    const other = point({ amount: 52000, role: "Data Engineer", location: "" });
    const posting = point({
      amount: 60000,
      relevant: true,
      from_posting: true,
      url: "job posting",
    });
    show({
      estimate: estimate({ data_points: [relevant, other, posting] }),
      used_sources: [relevant, other],
    });
    const card = await screen.findByTestId("salary-estimate");
    expect(within(card).getByTestId("salary-data-points")).toHaveTextContent(
      "3 usable figures, 1 for this role and place",
    );
    const [first, second] = within(card).getAllByTestId("salary-source");
    expect(first).toHaveAttribute("data-relevant", "true");
    expect(first).toHaveTextContent("Same role and place");
    expect(first).toHaveTextContent("Junior AI Engineer, Berlin");
    expect(second).not.toHaveAttribute("data-relevant");
    expect(second).not.toHaveTextContent("Same role and place");
    expect(second).toHaveTextContent("Data Engineer, place not stated");
    expect(within(card).getByTestId("salary-queries")).toHaveTextContent(
      "Junior AI Engineer salary Berlin",
    );
    expect(within(card).getByTestId("salary-method")).toHaveTextContent(
      "25th to the 75th percentile",
    );
    expect(within(card).getByTestId("salary-method")).toHaveTextContent("median");
    expect(card).toHaveTextContent("Estimate only, not financial advice.");
  });
});
