import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import {
  REVIEW_TABS,
  ReviewScreen,
  ReviewView,
  parseTab,
  type ReviewLocation,
  type ReviewTab,
} from "./ReviewView";
import {
  DISCLAIMER,
  makeDocument,
  makeExportReport,
  makeJob,
  makeReview,
  makeRevisionSummary,
  makeSuggestion,
  makeTailoring,
  renderAts,
  serveApi,
} from "./testing";
import type { CvReview } from "./types";

const router = { replace: vi.fn(), push: vi.fn() };
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/cv/1",
  useSearchParams: () => new URLSearchParams(search),
}));

beforeEach(() => {
  router.replace.mockClear();
  router.push.mockClear();
  search = "";
});

function location(overrides: Partial<ReviewLocation> = {}): ReviewLocation {
  return {
    tab: "findings",
    view: "parser",
    highlight: null,
    job: null,
    listing: null,
    comparedJobId: null,
    ...overrides,
  };
}

const revisions = [
  makeRevisionSummary({ id: 1, number: 1, is_head: false }),
  makeRevisionSummary({
    id: 5,
    number: 5,
    kind: "derived",
    is_head: true,
    approved: true,
    exported: ["docx", "pdf"],
  }),
];

/** A review in its richest state: decided and pending edits, an approved exported revision. */
function fullReview(): CvReview {
  return makeReview({
    document: makeDocument({ head_revision_id: 5, approved_revision_id: 5 }),
    suggestions: [
      makeSuggestion({ id: 1, status: "accepted" }),
      makeSuggestion({ id: 4, title: "Rename the heading", status: "rejected" }),
      makeSuggestion({
        id: 6,
        category: "tailoring",
        kind: "tailoring",
        source: "user_confirmed",
        title: "Add 'Kubernetes' to your skills",
      }),
    ],
  });
}

function serveEverything() {
  return serveApi({
    "GET /api/v1/jobs": () => [makeJob()],
    "GET /api/v1/ats/revisions/{revision_id}/exports": () => makeExportReport(),
    "POST /api/v1/ats/documents/{document_id}/tailoring": () =>
      makeTailoring({
        questions: [{ ...makeTailoring().questions[0]!, status: "confirmed", suggestion_id: 6 }],
      }),
  });
}

describe("ReviewScreen", () => {
  it("shows at a glance which revision is current and which is approved", () => {
    serveEverything();
    const older = [
      makeRevisionSummary({ id: 1, number: 1, is_head: false }),
      makeRevisionSummary({ id: 2, number: 2, kind: "derived", is_head: false, approved: true }),
      makeRevisionSummary({ id: 3, number: 3, kind: "derived", is_head: true }),
    ];
    renderAts(
      <ReviewScreen
        review={makeReview({ document: makeDocument({ approved_revision_id: 2 }) })}
        revisions={older}
        location={location()}
        onNavigate={vi.fn()}
      />,
    );
    expect(screen.getByTestId("ats-status")).toHaveTextContent(
      "Current revision: 3 · approved revision: 2 (older than the current one) · 2 edits to decide · the original is kept",
    );
  });

  it("opens the extracted text at a finding's lines when asked", async () => {
    serveEverything();
    const onNavigate = vi.fn();
    renderAts(
      <ReviewScreen
        review={makeReview()}
        revisions={[makeRevisionSummary()]}
        location={location()}
        onNavigate={onNavigate}
      />,
    );
    await userEvent.click(
      screen.getByRole("button", {
        name: "Show in the extracted text: The stored text order mixes the columns",
      }),
    );
    expect(onNavigate).toHaveBeenCalledWith({ tab: "text", highlight: { start: 4, end: 7 } });

    await userEvent.click(screen.getByRole("tab", { name: "Edits (2 to decide)" }));
    expect(onNavigate).toHaveBeenLastCalledWith({ tab: "edits" });
  });

  it.each(REVIEW_TABS)(
    "the %s view never shows a score, a match percentage or a promise",
    async (tab: ReviewTab) => {
      serveEverything();
      const { container } = renderAts(
        <ReviewScreen
          review={fullReview()}
          revisions={revisions}
          location={location({ tab, comparedJobId: tab === "tailoring" ? 3 : null })}
          onNavigate={vi.fn()}
        />,
      );
      if (tab === "export") await screen.findByTestId("ats-verification-report");
      if (tab === "tailoring") await screen.findByTestId("ats-tailoring-result");

      // The API's disclaimer is the one place that names a score — to say there is none.
      const copy = container.cloneNode(true) as HTMLElement;
      copy.querySelector('[data-testid="ats-disclaimer"]')?.remove();
      // Only what is shown: the theme's <style> tag (CSS variables such as
      // --jc-stage-interview-bg) is not copy.
      copy.querySelectorAll("style").forEach((style) => style.remove());
      const text = copy.textContent ?? "";
      expect(text).not.toMatch(/\bscor(e|es|ed|ing)\b/i);
      expect(text).not.toMatch(/\brating\b|\bgrade\b|\bout of (10|100)\b/i);
      expect(text).not.toMatch(
        /\d\s?%\s*(ATS\s*)?match|match(es|ed)?\s*(rate|percentage)|ATS match/i,
      );
      expect(text).not.toMatch(/\binterview/i);
      expect(text).not.toMatch(
        /\b(will|guaranteed to)\s+(pass|get|beat)\b|ATS[- ](proof|optimi[sz]ed|friendly)/i,
      );
      // No gauge of any kind.
      expect(
        container.querySelector('meter, progress, [role="meter"], [role="progressbar"]'),
      ).toBeNull();
    },
  );

  it("shows the API's disclaimer, which says there is no ATS score", () => {
    serveEverything();
    renderAts(
      <ReviewScreen
        review={fullReview()}
        revisions={revisions}
        location={location()}
        onNavigate={vi.fn()}
      />,
    );
    expect(screen.getByTestId("ats-disclaimer")).toHaveTextContent(DISCLAIMER);
  });

  it("falls back to the findings view for an unknown tab in the address", () => {
    expect(parseTab("export")).toBe("export");
    expect(parseTab("javascript:alert(1)")).toBe("findings");
    expect(parseTab(null)).toBe("findings");
  });
});

describe("ReviewView", () => {
  it("loads the review named in the address and keeps the open view in the address", async () => {
    const calls = serveApi({
      "GET /api/v1/ats/documents/{document_id}": () => makeReview(),
      "GET /api/v1/ats/documents/{document_id}/revisions": () => [makeRevisionSummary()],
    });
    renderAts(<ReviewView documentId="1" />);
    expect(await screen.findByRole("heading", { level: 1, name: "CV Studio" })).toBeVisible();
    expect(await screen.findByText("two_column_header_table.pdf")).toBeInTheDocument();
    expect(calls[0]).toMatchObject({ pathParams: { document_id: 1 } });

    await userEvent.click(await screen.findByRole("tab", { name: "Extracted text" }));
    expect(router.replace).toHaveBeenLastCalledWith("/cv/1?tab=text", { scroll: false });
  });

  it("restores the view, the highlighted lines and the job from the address", async () => {
    search = "tab=text&lines=4-7&order=both&listing=12";
    serveApi({
      "GET /api/v1/ats/documents/{document_id}": () => makeReview(),
      "GET /api/v1/ats/documents/{document_id}/revisions": () => [makeRevisionSummary()],
    });
    renderAts(<ReviewView documentId="1" />);
    await screen.findByRole("region", { name: /As laid out on the page/ });
    expect(screen.getByRole("tab", { name: "Extracted text" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(document.querySelectorAll('li[data-highlighted="true"]')).toHaveLength(8);
    // The way back keeps the job the page was opened for.
    expect(screen.getByRole("link", { name: "All reviews" })).toHaveAttribute(
      "href",
      "/cv?listing=12",
    );
  });

  it("explains a scanned PDF and offers the upload, with nothing that looks like a review", async () => {
    const calls = serveApi({
      "GET /api/v1/ats/documents/{document_id}": () =>
        makeReview({
          document: makeDocument({ status: "insufficient_text", head_revision_id: null }),
          insufficient_text: {
            message: "This PDF is a picture of a CV (a scan or an image export), not text.",
            how_to_fix: [
              "Choose 'Save as PDF' in your editor.",
              "Or upload the Word file (.docx) itself.",
            ],
            text_chars: 0,
            pages: 1,
            image_only_pages: [1],
          },
          findings: [],
          suggestions: [],
          head_revision: null,
          original_revision: null,
        }),
    });
    renderAts(<ReviewView documentId="2" />);
    const notice = await screen.findByTestId("ats-scanned");
    expect(notice).toHaveTextContent("This file has no readable text, so it was not reviewed");
    expect(notice).toHaveTextContent("This PDF is a picture of a CV");
    expect(
      within(notice)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Choose 'Save as PDF' in your editor.", "Or upload the Word file (.docx) itself."]);
    expect(within(notice).getByText("Upload a text-based version")).toBeInTheDocument();
    expect(within(notice).getByRole("button", { name: "Choose file" })).toBeEnabled();

    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.queryByTestId("ats-summary")).not.toBeInTheDocument();
    expect(screen.queryByTestId("ats-status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve|Export|Accept/ })).not.toBeInTheDocument();
    // No revisions are asked for: there are none.
    expect(calls.some((call) => call.path.endsWith("/revisions"))).toBe(false);
  });

  it("says so when the review does not exist, without asking the server for a bad id", async () => {
    const calls = serveApi({
      "GET /api/v1/ats/documents/{document_id}": () => {
        throw apiError(404);
      },
    });
    renderAts(<ReviewView documentId="9" />);
    expect(
      await screen.findByRole("heading", { name: "This review doesn't exist" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to all reviews" })).toHaveAttribute("href", "/cv");

    calls.length = 0;
    renderAts(<ReviewView documentId="../../etc" />);
    await waitFor(() =>
      expect(screen.getAllByRole("heading", { name: "This review doesn't exist" })).toHaveLength(2),
    );
    expect(calls).toHaveLength(0);
  });

  it("offers a retry when the review could not be loaded", async () => {
    serveApi({
      "GET /api/v1/ats/documents/{document_id}": () => {
        throw apiError(503, { message: "The server can't be reached.", retryable: true });
      },
    });
    renderAts(<ReviewView documentId="1" />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The review didn't load");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeEnabled();
  });
});
