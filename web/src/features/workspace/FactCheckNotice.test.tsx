import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import { FactCheckNotice, NEEDS_REVIEW_TITLE } from "./FactCheckNotice";
import type { FactCheck } from "./types";

type Statement = NonNullable<FactCheck["statements"]>[number];

function statement(overrides: Partial<Statement> & Pick<Statement, "id" | "text">): Statement {
  return {
    section: "cover_letter",
    verdict: "supported",
    method: "deterministic",
    claim_ids: ["C1"],
    evidence_ids: ["cv.md#0"],
    rule: "",
    reason: "",
    ...overrides,
  };
}

const STATEMENTS: Statement[] = [
  statement({ id: "S1", text: "I built a RAG chatbot in Python.", claim_ids: ["C1"] }),
  statement({
    id: "S2",
    text: "I led a team of twelve engineers.",
    verdict: "not_checked",
    method: "none",
    claim_ids: [],
    evidence_ids: [],
  }),
  statement({
    id: "S3",
    text: "I live in Berlin.",
    claim_ids: ["basics"],
    method: "llm",
  }),
  statement({ id: "S4", text: "Dear hiring team,", verdict: "not_material", method: "none" }),
];

function check(overrides: Partial<FactCheck>): FactCheck {
  return { status: "passed", issues: [], message: "", judge_reason: "", ...overrides };
}

describe("FactCheckNotice", () => {
  it("lists the statements the judge could not check when the draft needs review", () => {
    renderWithProviders(
      <FactCheckNotice
        factCheck={check({
          status: "needs_review",
          judge: "unavailable",
          judge_reason: "The AI judge did not answer.",
          statements: STATEMENTS,
        })}
        userEdited={false}
      />,
    );

    const notice = screen.getByTestId("fact-check");
    expect(notice).toHaveAttribute("data-status", "needs_review");
    expect(notice).toHaveTextContent(NEEDS_REVIEW_TITLE);
    expect(notice).toHaveTextContent("The AI judge did not answer.");
    const unchecked = within(notice).getByRole("list", {
      name: "Statements that were not checked",
    });
    expect(within(unchecked).getAllByRole("listitem")).toHaveLength(1);
    expect(unchecked).toHaveTextContent("I led a team of twelve engineers.");
    // Never presented as checked.
    expect(notice).not.toHaveTextContent("Fact-checked");
  });

  it("shows sentence by sentence how each statement was decided and what backs it", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <FactCheckNotice
        factCheck={check({ status: "passed", statements: STATEMENTS })}
        userEdited={false}
      />,
    );

    const table = screen.getByTestId("fact-check-statements");
    expect(table).toHaveTextContent("Sentence by sentence (3 checked statements)");
    await user.click(within(table).getByText(/Sentence by sentence/));

    const items = within(table).getAllByRole("listitem");
    expect(items.map((item) => item.getAttribute("data-verdict"))).toEqual([
      "supported",
      "not_checked",
      "supported",
      "not_material",
    ]);
    expect(items[0]).toHaveTextContent("Backed");
    expect(items[0]).toHaveTextContent("checked by rules");
    expect(items[0]).toHaveTextContent("Backed by: C1");
    expect(items[1]).toHaveTextContent("Not checked");
    expect(items[2]).toHaveTextContent("checked by the AI judge");
    expect(items[2]).toHaveTextContent("Backed by: your profile"); // "basics" is not a claim id
  });

  it("keeps the plain issue list for drafts saved before per-statement checks", () => {
    renderWithProviders(
      <FactCheckNotice
        factCheck={check({
          status: "issues",
          issues: [{ quote: "I led the migration to Kubernetes.", reason: "No claim backs it." }],
        })}
        userEdited
      />,
    );

    expect(screen.getByTestId("fact-check")).toHaveTextContent(
      "I led the migration to Kubernetes.",
    );
    expect(screen.queryByTestId("fact-check-statements")).not.toBeInTheDocument();
    expect(screen.getByTestId("fact-check")).toHaveTextContent("Your own edits after it");
  });
});
