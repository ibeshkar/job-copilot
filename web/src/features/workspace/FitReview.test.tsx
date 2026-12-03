import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { FitReview, type FitReviewProps } from "./FitReview";
import { GAP, makeFit, MET, PARTIAL, renderSignedIn } from "./testing";
import type { FitReviewRequest } from "./types";

function show(overrides: Partial<FitReviewProps> = {}) {
  const onDecide = vi.fn<(request: FitReviewRequest) => void>();
  renderSignedIn(
    <FitReview
      fit={makeFit()}
      pending
      busy={false}
      deciding={false}
      error={null}
      onDecide={onDecide}
      {...overrides}
    />,
  );
  return onDecide;
}

function card(id: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[data-requirement-id="${id}"]`);
  if (!found) throw new Error(`No requirement ${id} on the page`);
  return found;
}

describe("FitReview — summary", () => {
  it("shows the score with its explanation and the counts", () => {
    show();
    const summary = screen.getByTestId("fit-summary");
    expect(summary).toHaveTextContent("57 / 100");
    expect(within(summary).getByText("Weak match")).toBeInTheDocument();
    expect(within(summary).getByRole("heading", { name: "Why this score" })).toBeInTheDocument();
    expect(summary).toHaveTextContent(
      "Strong Python background; container orchestration is missing.",
    );
    expect(screen.getByTestId("fit-counts")).toHaveTextContent(
      "1 met · 1 partly met · 1 not found in your documents 1 must-have is not fully met.",
    );
    expect(within(summary).getByText("How is the score calculated?")).toBeInTheDocument();
  });

  it("separates blocking red flags from things worth checking", () => {
    show({
      fit: makeFit({
        red_flags: [
          { kind: "visa", message: "The role requires EU citizenship.", blocking: true },
          { kind: "language", message: "German B2 is preferred.", blocking: false },
        ],
      }),
    });
    expect(screen.getByText("Blocking for this job").closest("[data-tone]")).toHaveTextContent(
      "The role requires EU citizenship.",
    );
    expect(screen.getByText("Worth checking").closest("[data-tone]")).toHaveTextContent(
      "German B2 is preferred.",
    );
  });
});

describe("FitReview — requirement, evidence and gap together", () => {
  it("puts gaps first, each requirement with its status and its own evidence", () => {
    show();
    const groups = [...document.querySelectorAll("[data-group]")].map((group) =>
      group.getAttribute("data-group"),
    );
    expect(groups).toEqual(["missing", "partial", "met"]);

    const met = card(MET.id);
    expect(met).toHaveAttribute("data-status", "met");
    expect(within(met).getByRole("heading", { level: 4, name: "Python" })).toBeInTheDocument();
    expect(within(met).getByText("Met")).toBeInTheDocument();
    expect(within(met).getByText("Must-have")).toBeInTheDocument();
    expect(within(met).getByText("Your CV shows three years of Python.")).toBeInTheDocument();
    const evidence = within(met).getByRole("list", { name: "Evidence for: Python" });
    expect(evidence).toHaveTextContent("synthetic_cv.md");
    expect(evidence).toHaveTextContent("Built data pipelines in Python for three years.");
    expect(within(met).queryByTestId("gap")).not.toBeInTheDocument();
  });

  it("marks a missing requirement as not found, with an honest way to address it and a choice", () => {
    show();
    const missing = card(GAP.id);
    expect(within(missing).getByText("Gap")).toBeInTheDocument();
    const gap = within(missing).getByTestId("gap");
    expect(gap).toHaveTextContent("Not found in your documents");
    expect(gap).toHaveTextContent(
      "An honest way to address it: Say that you have used Docker and are learning Kubernetes.",
    );
    expect(within(gap).getByRole("button", { name: "Tell us about it: Kubernetes" })).toBeEnabled();
    expect(gap).toHaveTextContent("or continue without it");
    // Nothing is shown as evidence for something that was not found.
    expect(within(missing).queryByText("Evidence from your documents")).not.toBeInTheDocument();
  });

  it("shows a partly met requirement with both its evidence and what is missing", () => {
    show();
    const partial = card(PARTIAL.id);
    expect(within(partial).getByText("Partly met")).toBeInTheDocument();
    expect(within(partial).getByText("Nice-to-have")).toBeInTheDocument();
    expect(
      within(partial).getByRole("list", { name: "Evidence for: Built a RAG chatbot" }),
    ).toHaveTextContent("DocuMind: a retrieval chatbot over PDF manuals.");
    expect(within(partial).getByTestId("gap")).toHaveTextContent(
      "Only partly covered by your documents",
    );
  });

  it("filters to the gaps only, and back", async () => {
    const user = userEvent.setup();
    show();
    const filter = screen.getByRole("radiogroup", { name: "Which requirements to show" });
    expect(within(filter).getByRole("radio", { name: "All (3)" })).toBeChecked();

    await user.click(within(filter).getByRole("radio", { name: "Gaps only (2)" }));
    expect(document.querySelectorAll("[data-requirement-id]")).toHaveLength(2);
    expect(document.querySelector(`[data-requirement-id="${MET.id}"]`)).toBeNull();

    await user.click(within(filter).getByRole("radio", { name: "All (3)" }));
    expect(document.querySelectorAll("[data-requirement-id]")).toHaveLength(3);
  });

  it("says so when there are no gaps to show", async () => {
    const user = userEvent.setup();
    show({
      fit: makeFit({
        requirements: [MET],
        gaps: [],
        counts: { met: 1, partial: 0, missing: 0, must_gaps: 0 },
      }),
    });
    await user.click(screen.getByRole("radio", { name: "Gaps only (0)" }));
    expect(
      screen.getByText("No gaps: every requirement is met by your documents."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show all requirements" }));
    expect(card(MET.id)).toBeInTheDocument();
  });

  it("warns that the evidence may be incomplete when nothing at all was found", () => {
    const bare = [MET, PARTIAL, GAP].map((item) => ({
      ...item,
      status: "missing" as const,
      evidence: [],
    }));
    show({
      fit: makeFit({
        requirements: bare,
        gaps: bare.map((item) => item.id),
        counts: { met: 0, partial: 0, missing: 3, must_gaps: 2 },
      }),
    });
    const notice = screen.getByTestId("evidence-incomplete");
    expect(notice).toHaveTextContent("The evidence may be incomplete");
    expect(within(notice).getByRole("link", { name: "Check your documents" })).toHaveAttribute(
      "href",
      "/welcome",
    );
  });

  it("shows the server's warnings (for example a degraded search) as notices", () => {
    show({ warnings: ["The document search ran without re-ranking; evidence may be incomplete."] });
    expect(
      screen.getByText("The document search ran without re-ranking; evidence may be incomplete."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("evidence-incomplete")).not.toBeInTheDocument();
  });
});

describe("FitReview — the decision", () => {
  it("continues with one click", async () => {
    const user = userEvent.setup();
    const onDecide = show({ instructions: "Check the requirements and the gaps." });
    const decision = screen.getByTestId("fit-decision");
    expect(decision).toHaveTextContent("Check the requirements and the gaps.");
    await user.click(within(decision).getByRole("button", { name: "Continue to claim review" }));
    expect(onDecide).toHaveBeenCalledExactlyOnceWith({ action: "continue" });
  });

  it("adds information from a gap: opens the field with focus and sends the text", async () => {
    const user = userEvent.setup();
    const onDecide = show();
    await user.click(screen.getByRole("button", { name: "Tell us about it: Kubernetes" }));
    const field = await screen.findByRole("textbox", {
      name: "What should I know that your documents don't say?",
    });
    expect(field).toHaveValue("About “Kubernetes”: ");
    await waitFor(() => expect(field).toHaveFocus());
    await user.type(field, "I ran a small cluster at university.");
    await user.click(screen.getByRole("button", { name: "Re-check with this information" }));
    expect(onDecide).toHaveBeenCalledExactlyOnceWith({
      action: "add_context",
      text: "About “Kubernetes”: I ran a small cluster at university.",
    });
  });

  it("does not send empty information", async () => {
    const user = userEvent.setup();
    const onDecide = show();
    await user.click(screen.getByRole("button", { name: "Add information and re-check" }));
    expect(screen.getByRole("button", { name: "Re-check with this information" })).toBeDisabled();
    expect(onDecide).not.toHaveBeenCalled();
  });

  it("asks before stopping", async () => {
    const user = userEvent.setup();
    const onDecide = show();
    await user.click(screen.getByRole("button", { name: "Stop — not a fit" }));
    const dialog = await screen.findByRole("dialog", { name: "Stop this application?" });
    expect(onDecide).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Stop — not a fit" }));
    expect(onDecide).toHaveBeenCalledExactlyOnceWith({ action: "stop" });
  });

  it("disables the decision while a run is working", () => {
    show({ busy: true });
    expect(screen.getByRole("button", { name: "Continue to claim review" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add information and re-check" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop — not a fit" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Tell us about it/ })).not.toBeInTheDocument();
  });

  it("shows the server's message next to the field it is about", async () => {
    const user = userEvent.setup();
    show({
      error: apiError(422, {
        code: "invalid_input",
        message: "Please check your input.",
        fields: { text: "Please write what I should know." },
      }),
    });
    await user.click(screen.getByRole("button", { name: "Add information and re-check" }));
    expect(screen.getByText("Please write what I should know.")).toBeInTheDocument();
  });

  it("after the decision: shows what was decided and no decision buttons", () => {
    show({ pending: false, reviewAction: "continue" });
    expect(screen.getByTestId("fit-decision-taken")).toHaveTextContent(/chose to continue/);
    expect(screen.queryByTestId("fit-decision")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Tell us about it/ })).not.toBeInTheDocument();
    expect(within(card(GAP.id)).getByTestId("gap")).toHaveTextContent(
      "It stays a gap: it is never claimed in your letter.",
    );
  });
});
