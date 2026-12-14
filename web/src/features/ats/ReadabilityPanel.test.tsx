import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { ReadabilityPanel } from "./ReadabilityPanel";
import {
  DISCLAIMER,
  makeFinding,
  makeReview,
  makeRevision,
  makeRubric,
  makeSuggestion,
  renderAts,
  serveApi,
} from "./testing";
import type { AtsRubric, CvReview } from "./types";

/** The rubric with two more parseability checks, which this review's findings do not name. */
function rubricWithPassingChecks(): AtsRubric {
  const rubric = makeRubric();
  const base = rubric.checks[0]!;
  rubric.checks.push(
    { ...base, id: "section_headings", title: "Section headings" },
    { ...base, id: "image_only", title: "Scanned or image-only content" },
  );
  return rubric;
}

/** The default review, with exactly one pending edit for the reading-order issue. */
function oneEditReview(): CvReview {
  return makeReview({
    rubric: rubricWithPassingChecks(),
    suggestions: [makeSuggestion()],
  });
}

function renderPanel(review: CvReview = oneEditReview(), selectedKey: string | null = null) {
  const handlers = {
    onSelect: vi.fn(),
    onShowLines: vi.fn(),
    onOpenExtracted: vi.fn(),
    onOpenVersions: vi.fn(),
    onOpenTailor: vi.fn(),
  };
  renderAts(<ReadabilityPanel review={review} selectedKey={selectedKey} {...handlers} />);
  return handlers;
}

function issue(name: string): HTMLElement {
  return screen.getByRole("article", { name });
}

describe("ReadabilityPanel", () => {
  it("counts checks passed and issues found, with no score", () => {
    renderPanel();
    expect(screen.getByRole("heading", { level: 2, name: "ATS readability" })).toBeVisible();
    expect(screen.getByTestId("ats-summary")).toHaveTextContent("2 checks passed2 issues");
    const passed = screen.getByRole("list", { name: "Checks passed" });
    expect(
      within(passed)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Section headings: passed", "Scanned or image-only content: passed"]);
    // Issues come most severe first.
    expect(
      within(screen.getByRole("list", { name: "Issues" }))
        .getAllByRole("article")
        .map((card) => card.getAttribute("data-finding")),
    ).toEqual(["reading_order", "graphics"]);
  });

  it("opens one issue at a time: title, impact, Extracted and Suggested fix", async () => {
    const handlers = renderPanel(oneEditReview(), "reading_order");
    const open = issue("The stored text order mixes the columns");
    const toggle = within(open).getByRole("button", { name: /^The stored text order/ });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveAccessibleName("The stored text order mixes the columns. Blocks parsing.");
    expect(within(open).getByText(/reads the sidebar and the main column as one/)).toBeVisible();
    expect(within(open).getByText("Extracted").parentElement).toHaveTextContent(
      "Skills / Profile / Skill / Level",
    );
    // One sentence each: the change itself (Apply fix does it), then what applying does.
    expect(within(open).getByText("Suggested fix").parentElement).toHaveTextContent(
      /^Suggested fixRead the columns one after the other, so the export holds every line once\.$/,
    );
    expect(
      within(open).getByText(
        "Apply fix saves the change as a new revision and keeps your original file.",
      ),
    ).toBeVisible();

    const closed = issue("1 picture in the file");
    const closedToggle = within(closed).getByRole("button", { name: /^1 picture/ });
    expect(closedToggle).toHaveAttribute("aria-expanded", "false");
    expect(within(closed).queryByText("Extracted")).not.toBeInTheDocument();

    await userEvent.click(closedToggle);
    expect(handlers.onSelect).toHaveBeenLastCalledWith("graphics");
    await userEvent.click(toggle);
    expect(handlers.onSelect).toHaveBeenLastCalledWith(null);
  });

  it("shows the measured evidence when an issue has no excerpt", () => {
    renderPanel(oneEditReview(), "graphics");
    const open = issue("1 picture in the file");
    // The first "Measured" is the box; the second is a label in Details.
    expect(within(open).getAllByText("Measured")[0]?.parentElement).toHaveTextContent(
      "1 picture found.",
    );
    expect(within(open).getByText(/The single-column export fixes this/)).toBeVisible();
    // No edit to apply: the label says who fixes it.
    expect(within(open).getByText(/^Suggested fix/)).toHaveTextContent(
      "Suggested fix · Fixed by the single-column export",
    );
    expect(within(open).queryByRole("button", { name: /Apply fix/ })).not.toBeInTheDocument();
  });

  it("Apply fix accepts exactly the issue's edit and says a new revision was made", async () => {
    const calls = serveApi({
      "POST /api/v1/ats/suggestions/{suggestion_id}/accept": () => ({
        suggestion: makeSuggestion({ status: "accepted" }),
        revision: makeRevision({ id: 9, number: 2, kind: "derived" }),
        revision_created: true,
        original_revision_id: 1,
        suggestions_pending: 0,
      }),
    });
    renderPanel(oneEditReview(), "reading_order");
    await userEvent.click(
      screen.getByRole("button", { name: "Apply fix: Read the columns one after the other" }),
    );
    expect(calls).toEqual([
      expect.objectContaining({
        method: "POST",
        path: "/api/v1/ats/suggestions/{suggestion_id}/accept",
        pathParams: { suggestion_id: 1 },
      }),
    ]);
    expect(await screen.findByTestId("cv-issue-outcome")).toHaveTextContent(
      "Fix applied: revision 2 was made. Your original file is kept.",
    );
  });

  it("Dismiss rejects the edit; a failed decision keeps the buttons and shows the error", async () => {
    let fail = true;
    const calls = serveApi({
      "POST /api/v1/ats/suggestions/{suggestion_id}/reject": () => {
        if (fail) throw apiError(503, { message: "The server can't be reached." });
        return {
          suggestion: makeSuggestion({ status: "rejected" }),
          revision: makeRevision(),
          revision_created: false,
          original_revision_id: 1,
          suggestions_pending: 0,
        };
      },
    });
    renderPanel(oneEditReview(), "reading_order");
    const dismiss = screen.getByRole("button", {
      name: "Dismiss: Read the columns one after the other",
    });
    await userEvent.click(dismiss);
    expect(await screen.findByRole("alert")).toHaveTextContent("The decision was not saved");
    expect(dismiss).toBeEnabled();

    fail = false;
    await userEvent.click(dismiss);
    expect(await screen.findByTestId("cv-issue-outcome")).toHaveTextContent(
      "Dismissed. The CV stays as it is.",
    );
    expect(calls.map((call) => call.pathParams)).toEqual([
      { suggestion_id: 1 },
      { suggestion_id: 1 },
    ]);
  });

  it("sends an issue with several edits to Versions, where each is decided on its own", async () => {
    // The default review has two pending edits for the reading-order issue.
    const handlers = renderPanel(
      makeReview({ rubric: rubricWithPassingChecks() }),
      "reading_order",
    );
    const open = issue("The stored text order mixes the columns");
    expect(within(open).queryByRole("button", { name: /Apply fix/ })).not.toBeInTheDocument();
    expect(within(open).getByText(/2 edits are proposed for this issue/)).toBeVisible();
    await userEvent.click(within(open).getByRole("button", { name: "Review the edits" }));
    expect(handlers.onOpenVersions).toHaveBeenCalledTimes(1);
  });

  it("keeps each issue's location, certainty and rubric source behind Details", async () => {
    const handlers = renderPanel(oneEditReview(), "reading_order");
    const open = issue("The stored text order mixes the columns");
    await userEvent.click(within(open).getByText("Details and sources"));
    expect(within(open).getByText(/Page 1, lines 5–8/)).toBeVisible();
    expect(within(open).getByText(/Medium confidence\. Columns are detected/)).toBeVisible();
    const link = within(open).getByRole("link", { name: /Textkernel: Improving Information/ });
    expect(link).toHaveAttribute(
      "href",
      "https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes",
    );
    expect(within(open).getByText("1 Dec 2026")).toHaveAttribute("datetime", "2026-12-01");
    expect(
      within(open).getByRole("table", { name: "The numbers behind this issue" }),
    ).toBeInTheDocument();

    await userEvent.click(
      within(open).getByRole("button", {
        name: "Show in the extracted text: The stored text order mixes the columns",
      }),
    );
    expect(handlers.onShowLines).toHaveBeenCalledWith({ start: 4, end: 7 });
  });

  it("opens the extracted text and shows the disclaimer, measurements and file facts", async () => {
    const handlers = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "View extracted text" }));
    expect(handlers.onOpenExtracted).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("ats-disclaimer")).toHaveTextContent(DISCLAIMER);
    expect(
      within(screen.getByTestId("ats-measurements")).getByRole("row", {
        name: "Text columns 2",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/PDF, .* · reviewed/)).toBeInTheDocument();
  });

  it("says so when no parseability problem was measured", () => {
    renderPanel(makeReview({ findings: [], suggestions: [], rubric: rubricWithPassingChecks() }));
    expect(screen.getByTestId("ats-summary")).toHaveTextContent("3 checks passedno issues");
    expect(screen.getByTestId("ats-no-parseability-findings")).toHaveTextContent(
      /No parseability problem was measured/,
    );
  });

  it("points to Tailor to job for notes about one job, and to Versions for other edits", async () => {
    const review = oneEditReview();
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
    review.suggestions.push(
      makeSuggestion({ id: 6, category: "tailoring", kind: "tailoring", finding_key: null }),
    );
    const handlers = renderPanel(review);
    // Tailoring is not a readability issue.
    expect(screen.queryByRole("article", { name: /Kotlin/ })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /1 other edit waits for your decision under Versions\. 1 note about one job/,
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Versions" }));
    await waitFor(() => expect(handlers.onOpenVersions).toHaveBeenCalledTimes(1));
  });

  it("renders text from the CV as text, never as markup", () => {
    const review = makeReview({
      findings: [makeFinding({ excerpt: "<img src=x onerror=alert(1)> Skills" })],
    });
    renderPanel(review, "reading_order");
    expect(screen.getByText("<img src=x onerror=alert(1)> Skills")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });
});
