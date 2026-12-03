import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { FindingsPanel } from "./FindingsPanel";
import { DISCLAIMER, makeFinding, makeReview, renderAts } from "./testing";

function renderPanel(review = makeReview(), pendingEdits = 2) {
  const handlers = {
    onShowLines: vi.fn(),
    onOpenEdits: vi.fn(),
    onOpenTailoring: vi.fn(),
    onOpenExport: vi.fn(),
  };
  renderAts(<FindingsPanel review={review} pendingEdits={pendingEdits} {...handlers} />);
  return handlers;
}

describe("FindingsPanel", () => {
  it("shows parseability and tailoring as two separately labelled groups", () => {
    const review = makeReview();
    review.findings.push(
      makeFinding({
        key: "skill:kotlin",
        rubric_id: "job_keywords",
        kind: "tailoring",
        severity: "cosmetic",
        title: "The posting names Kotlin; the CV does not",
        location: {},
        excerpt: "",
      }),
    );
    renderPanel(review);

    const parseability = screen.getByRole("region", {
      name: "Parseability: can a parser read this file?",
    });
    const tailoring = screen.getByRole("region", {
      name: "Optional: tailoring to a specific job",
    });
    expect(
      within(parseability).getByRole("heading", {
        name: "The stored text order mixes the columns",
      }),
    ).toBeInTheDocument();
    expect(within(parseability).queryByText(/Kotlin/)).not.toBeInTheDocument();
    expect(
      within(tailoring).getByRole("heading", { name: "The posting names Kotlin; the CV does not" }),
    ).toBeInTheDocument();
    expect(within(tailoring).getByText(/Separate from parseability/)).toBeInTheDocument();
  });

  it("gives each finding its location, measurement, impact, fix, severity and certainty", () => {
    renderPanel();
    const card = screen.getByRole("article", { name: "The stored text order mixes the columns" });
    expect(within(card).getByText("Blocks parsing")).toBeInTheDocument();
    expect(within(card).getByText(/Page 1, lines 5–8/)).toBeInTheDocument();
    expect(within(card).getByText("Skills / Profile / Skill / Level")).toBeInTheDocument();
    expect(within(card).getByText(/adjacent in 11 of 40 line pairs/)).toBeInTheDocument();
    expect(within(card).getByText(/reads the sidebar and the main column/)).toBeInTheDocument();
    expect(
      within(card).getByText(/Accept 'Read the columns one after the other'/),
    ).toBeInTheDocument();
    expect(within(card).getByText(/Fixed by accepting an edit/)).toBeInTheDocument();
    expect(within(card).getByText(/Medium confidence\. Columns are detected/)).toBeInTheDocument();
  });

  it("names the rubric entry with its source link and the date the page was read", () => {
    renderPanel();
    const card = screen.getByRole("article", { name: "The stored text order mixes the columns" });
    expect(within(card).getByText("Reading order")).toBeInTheDocument();
    const link = within(card).getByRole("link", { name: /Textkernel: Improving Information/ });
    expect(link).toHaveAttribute(
      "href",
      "https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes",
    );
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(card).getByText("1 Dec 2026")).toHaveAttribute("datetime", "2026-12-01");
    // The numbers behind the finding.
    const numbers = within(card).getByRole("table", { name: "The numbers behind this finding" });
    expect(
      within(numbers).getByRole("row", {
        name: "Adjacent lines that come from different columns 11",
      }),
    ).toBeInTheDocument();
  });

  it("asks to show a finding's lines in the extracted text", async () => {
    const handlers = renderPanel();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Show in the extracted text: The stored text order mixes the columns",
      }),
    );
    expect(handlers.onShowLines).toHaveBeenCalledWith({ start: 4, end: 7 });
    // A finding about the whole page has no lines to show.
    const picture = screen.getByRole("article", { name: "1 picture in the file" });
    expect(within(picture).queryByRole("button")).not.toBeInTheDocument();
    expect(within(picture).getByText("Page 1")).toBeInTheDocument();
  });

  it("summarises counts first, with one primary action, and shows the API's disclaimer", async () => {
    const handlers = renderPanel(makeReview(), 2);
    const summary = screen.getByTestId("ats-summary");
    expect(
      within(summary)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "1finding blocks parsing",
      "0findings may lose information",
      "1cosmetic finding",
      "2proposed edits wait for your decision",
    ]);
    expect(screen.getByTestId("ats-disclaimer")).toHaveTextContent(DISCLAIMER);
    await userEvent.click(screen.getByRole("button", { name: "Review 2 proposed edits" }));
    expect(handlers.onOpenEdits).toHaveBeenCalledTimes(1);
  });

  it("says so when no parseability problem was measured and moves on to approval", async () => {
    const handlers = renderPanel(makeReview({ findings: [], suggestions: [] }), 0);
    expect(screen.getByTestId("ats-no-parseability-findings")).toHaveTextContent(
      /No parseability problem was measured/,
    );
    await userEvent.click(screen.getByRole("button", { name: "Continue to approve and export" }));
    expect(handlers.onOpenExport).toHaveBeenCalledTimes(1);
  });

  it("shows the measurements table with the API's numbers", () => {
    renderPanel();
    const table = screen.getByTestId("ats-measurements");
    expect(
      within(table).getByRole("row", {
        name: "Adjacent lines that come from different columns 11",
      }),
    ).toBeInTheDocument();
    expect(
      within(table).getByRole("row", {
        name: "Lines read under a different section heading than on the page 20",
      }),
    ).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: "Text columns 2" })).toBeInTheDocument();
  });

  it("renders text from the CV as text, never as markup", () => {
    const review = makeReview({
      findings: [makeFinding({ excerpt: "<img src=x onerror=alert(1)> Skills" })],
    });
    renderPanel(review);
    expect(screen.getByText("<img src=x onerror=alert(1)> Skills")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });
});
