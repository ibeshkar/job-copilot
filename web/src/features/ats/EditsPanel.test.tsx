import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { EditsPanel } from "./EditsPanel";
import {
  makeReview,
  makeRevision,
  makeRevisionSummary,
  makeSuggestion,
  renderAts,
  serveApi,
} from "./testing";
import type { CvDecision, CvReview, CvRevisionSummary } from "./types";

const REFUSAL =
  "Not in your CV or your confirmed facts: '97', '$2M', 'Kubernetes'. A reworded line may not add figures, dates, names or skills. If this is real experience, add it to your confirmed facts first.";

function decision(id: number, status: "accepted" | "rejected", created: boolean): CvDecision {
  return {
    suggestion: makeSuggestion({ id, status }),
    revision: makeRevision({ id: 2, number: 2, kind: "derived" }),
    revision_created: created,
    original_revision_id: 1,
    suggestions_pending: 1,
  };
}

function renderPanel(
  review: CvReview = makeReview(),
  revisions: CvRevisionSummary[] = [makeRevisionSummary()],
) {
  const handlers = { onOpenExport: vi.fn(), onOpenTailoring: vi.fn() };
  renderAts(<EditsPanel review={review} revisions={revisions} {...handlers} />);
  return handlers;
}

describe("EditsPanel: deciding edits one by one", () => {
  it("shows the current and the proposed text side by side with the reason and the fact check", () => {
    renderPanel();
    const card = screen.getByRole("article", { name: "Rename the heading to 'Work Experience'" });
    expect(within(card).getByText("Current text")).toBeInTheDocument();
    expect(within(card).getByText("Proposed text")).toBeInTheDocument();
    expect(card.querySelector('[data-side="original"]')).toHaveTextContent(
      "Current textWhere I've Worked",
    );
    expect(card.querySelector('[data-side="proposed"]')).toHaveTextContent(
      "Proposed textWork Experience",
    );
    expect(within(card).getByText("Only the heading changes.")).toBeInTheDocument();
    expect(within(card).getByText("Fact check: nothing new")).toBeInTheDocument();
    expect(within(card).getByText("Needs your decision")).toBeInTheDocument();
    expect(screen.getByTestId("ats-edits-status-line")).toHaveTextContent(
      "2 edits wait for your decision.",
    );
  });

  it("accepts exactly the one edit that was clicked and says a new revision was made", async () => {
    const calls = serveApi({
      "POST /api/v1/ats/suggestions/{suggestion_id}/accept": () => decision(4, "accepted", true),
    });
    renderPanel();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Accept change to Rename the heading to 'Work Experience'",
      }),
    );

    const card = screen.getByRole("article", { name: "Rename the heading to 'Work Experience'" });
    await within(card).findByText(/Revision 2 is now the current revision and is not approved yet/);
    const posts = calls.filter((call) => call.method === "POST");
    expect(posts).toHaveLength(1);
    expect(posts[0]).toMatchObject({
      path: "/api/v1/ats/suggestions/{suggestion_id}/accept",
      pathParams: { suggestion_id: 4 },
    });
    // No bulk action exists anywhere in the view.
    expect(screen.queryByRole("button", { name: /accept all|apply all/i })).not.toBeInTheDocument();
  });

  it("rejects one edit; the current revision stays as it is", async () => {
    const calls = serveApi({
      "POST /api/v1/ats/suggestions/{suggestion_id}/reject": () => decision(1, "rejected", false),
    });
    renderPanel();
    await userEvent.click(
      screen.getByRole("button", { name: "Reject change to Read the columns one after the other" }),
    );
    const card = screen.getByRole("article", { name: "Read the columns one after the other" });
    await within(card).findByText(/The current revision is unchanged \(revision 2\)/);
    expect(calls.filter((call) => call.method === "POST")).toEqual([
      expect.objectContaining({
        path: "/api/v1/ats/suggestions/{suggestion_id}/reject",
        pathParams: { suggestion_id: 1 },
      }),
    ]);
  });

  it("shows decided edits as accepted or rejected and still lets the user change their mind", () => {
    renderPanel(
      makeReview({
        suggestions: [
          makeSuggestion({ id: 1, status: "accepted" }),
          makeSuggestion({ id: 4, title: "Rename the heading", status: "rejected" }),
        ],
      }),
    );
    const accepted = screen.getByRole("article", { name: "Read the columns one after the other" });
    expect(within(accepted).getByText("Accepted: in the current revision")).toBeInTheDocument();
    expect(within(accepted).getByRole("button", { name: /^Accept change/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(accepted).getByRole("button", { name: /^Reject change/ })).toBeEnabled();
    const rejected = screen.getByRole("article", { name: "Rename the heading" });
    expect(within(rejected).getByText("Rejected: not in your CV")).toBeInTheDocument();
    expect(screen.getByTestId("ats-edits-status-line")).toHaveTextContent(
      "Every edit has a decision.",
    );
    expect(screen.getByRole("button", { name: "Continue to approve and export" })).toBeEnabled();
  });

  it("keeps the edit undecided and shows the error when the decision could not be saved", async () => {
    serveApi({
      "POST /api/v1/ats/suggestions/{suggestion_id}/accept": () => {
        throw apiError(503, { message: "The server can't be reached." });
      },
    });
    renderPanel();
    await userEvent.click(
      screen.getByRole("button", { name: "Accept change to Read the columns one after the other" }),
    );
    const card = screen.getByRole("article", { name: "Read the columns one after the other" });
    expect(await within(card).findByRole("alert")).toHaveTextContent(
      "The server can't be reached.",
    );
    expect(within(card).getByText("Needs your decision")).toBeInTheDocument();
  });

  it("flags new words and unsupported items of an edit", () => {
    renderPanel(
      makeReview({
        suggestions: [
          makeSuggestion({
            id: 9,
            category: "tailoring",
            kind: "wording",
            source: "user",
            title: "Reword this line",
            grounding: { status: "flagged", unsupported: [], new_words: ["robust", "scalable"] },
          }),
        ],
      }),
    );
    const own = screen.getByRole("region", { name: "Your own wording" });
    const card = within(own).getByRole("article", { name: "Reword this line" });
    expect(within(card).getByText("Fact check: new words")).toBeInTheDocument();
    expect(
      within(within(card).getByRole("list", { name: "New words" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["robust", "scalable"]);
  });
});

describe("EditsPanel: your own wording", () => {
  it("refuses a fabricated metric, lists what is not in the CV and keeps the text", async () => {
    const calls = serveApi({
      "POST /api/v1/ats/documents/{document_id}/suggestions": () => {
        throw apiError(422, {
          code: "invalid_input",
          message: REFUSAL,
          fields: { text: REFUSAL },
        });
      },
    });
    renderPanel();
    const form = screen.getByTestId("ats-own-wording");
    await userEvent.selectOptions(within(form).getByLabelText("Line to reword"), "b2");
    expect(
      within(form).getByText(/Cut nightly pipeline runtime by 42%/, { selector: "blockquote" }),
    ).toBeInTheDocument();

    const typed = "- Cut nightly pipeline runtime by 97% and saved $2M using Kubernetes.";
    await userEvent.type(within(form).getByLabelText("Your wording"), typed);
    await userEvent.click(within(form).getByRole("button", { name: "Check and add as an edit" }));

    const refused = await within(form).findByTestId("ats-unsupported");
    expect(refused).toHaveAttribute("role", "alert");
    expect(
      within(within(refused).getByRole("list", { name: "Not in your CV" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["97", "$2M", "Kubernetes"]);
    // The server's sentence is under the field, and the user's text is still there.
    expect(within(form).getByLabelText("Your wording")).toHaveValue(typed);
    expect(within(form).getByLabelText("Your wording")).toHaveAccessibleDescription(
      expect.stringContaining("Not in your CV or your confirmed facts"),
    );
    expect(calls.at(-1)).toMatchObject({
      pathParams: { document_id: 1 },
      body: { block_id: "b2", text: typed },
    });
  });

  it("adds a supported wording as a pending edit and empties the field", async () => {
    serveApi({
      "POST /api/v1/ats/documents/{document_id}/suggestions": () =>
        makeSuggestion({ id: 9, source: "user", category: "tailoring", kind: "wording" }),
    });
    renderPanel();
    const form = screen.getByTestId("ats-own-wording");
    await userEvent.type(within(form).getByLabelText("Your wording"), "Mira K. Solberg");
    await userEvent.click(within(form).getByRole("button", { name: "Check and add as an edit" }));
    expect(await within(form).findByText(/Added as a pending edit/)).toBeInTheDocument();
    await waitFor(() => expect(within(form).getByLabelText("Your wording")).toHaveValue(""));
  });

  it("restores an unsent wording after the page was reloaded", async () => {
    window.localStorage.setItem(
      "jc:draft:v1:u7:ats:1:own-wording:r1",
      JSON.stringify({
        savedAt: "2026-12-02T08:00:00.000Z",
        value: { blockId: "b2", text: "- Cut nightly pipeline runtime by 42%." },
      }),
    );
    renderPanel();
    const form = screen.getByTestId("ats-own-wording");
    await waitFor(() =>
      expect(within(form).getByLabelText("Your wording")).toHaveValue(
        "- Cut nightly pipeline runtime by 42%.",
      ),
    );
    expect(within(form).getByLabelText("Line to reword")).toHaveValue("b2");
    expect(within(form).getByText("Unsent wording is kept in this browser.")).toBeInTheDocument();
  });
});

describe("EditsPanel: revision history", () => {
  const revisions = [
    makeRevisionSummary({ id: 1, number: 1, is_head: false }),
    makeRevisionSummary({
      id: 2,
      number: 2,
      kind: "derived",
      is_head: false,
      approved: true,
      approved_at: "2026-12-02T09:00:00Z",
      exported: ["docx", "pdf"],
      change_note: "Accepted: Read the columns one after the other",
    }),
    makeRevisionSummary({
      id: 3,
      number: 3,
      kind: "derived",
      is_head: true,
      change_note: "Accepted: Write the table as lines",
    }),
  ];

  it("marks the original, the current and the approved revision", () => {
    renderPanel(makeReview(), revisions);
    const items = within(screen.getByTestId("ats-revisions")).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Revision 1");
    expect(items[0]).toHaveTextContent("Original: kept as uploaded");
    expect(items[0]).not.toHaveTextContent("Current");
    expect(items[1]).toHaveTextContent("Approved 2 Dec 2026");
    expect(items[1]).toHaveTextContent("Exported as DOCX and PDF.");
    expect(items[1]).not.toHaveTextContent("Current");
    expect(items[2]).toHaveTextContent("Current");
    expect(items[2]).not.toHaveTextContent("Approved");
    expect(items[2]).toHaveAttribute("data-head", "true");
  });

  it("opens the original revision's text, unchanged", async () => {
    const calls = serveApi({
      "GET /api/v1/ats/revisions/{revision_id}": () =>
        makeRevision({ id: 1, text: "Skills\nProfile\n<b>Skill</b>" }),
    });
    renderPanel(makeReview(), revisions);
    const toggle = screen.getByRole("button", { name: "View text of revision 1" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    const text = await screen.findByRole("region", { name: "Text of revision 1" });
    expect(text).toHaveTextContent("Skills Profile <b>Skill</b>");
    expect(text.querySelector("b")).toBeNull();
    expect(calls[0]).toMatchObject({ pathParams: { revision_id: 1 } });
    expect(screen.getByRole("button", { name: "Hide text of revision 1" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });
});
