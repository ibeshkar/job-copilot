import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { approvalDecisionBody } from "./api";
import { ApprovalCard } from "./ApprovalCard";
import { makeApproval, MODEL_URL, serveApi, trackerAction, urlAction } from "./testing";

describe("ApprovalCard: a link the copilot wants to open", () => {
  it("shows the exact address as plain text with the site emphasised, and no link", () => {
    renderWithProviders(<ApprovalCard approval={makeApproval()} onDecide={vi.fn()} />);
    const card = screen.getByRole("region", { name: "The copilot wants to open this link" });
    expect(card).toHaveAttribute("data-kind", "url_fetch");

    const box = within(card).getByTestId("approval-url");
    expect(box.textContent).toBe(MODEL_URL); // complete, unshortened, unchanged
    expect(box.querySelector("strong")?.textContent).toBe("jobs.example.com");
    expect(within(card).getByTestId("approval-host")).toHaveTextContent("jobs.example.com");

    // Reading the card must not be able to open the address.
    expect(within(card).queryByRole("link")).toBeNull();
    expect(card.querySelector("a")).toBeNull();
    expect(card.querySelector("[href]")).toBeNull();

    // Why: the tool and what it would do (without repeating the address).
    expect(card).toHaveTextContent("Read job postings — Open this link and read the job posting");
    expect(card).toHaveTextContent("you did not type it in your last message");
    expect(within(card).getByText("Needs your decision")).toBeInTheDocument();
  });

  it("shows a very long address in full", () => {
    const url = `https://jobs.example.com/a?${"q=".padEnd(900, "x")}&end=1`;
    renderWithProviders(
      <ApprovalCard approval={makeApproval([urlAction({ url })])} onDecide={vi.fn()} />,
    );
    expect(screen.getByTestId("approval-url").textContent).toBe(url);
  });

  it("points out a misleading user-name part and an unencrypted address", () => {
    const url = "http://jobs.example.com@evil.example/collect";
    renderWithProviders(
      <ApprovalCard approval={makeApproval([urlAction({ url })])} onDecide={vi.fn()} />,
    );
    expect(screen.getByTestId("approval-url").textContent).toBe(url);
    expect(screen.getByTestId("approval-host")).toHaveTextContent("evil.example");
    const cautions = screen.getByRole("list", { name: "Check before you approve" });
    expect(cautions).toHaveTextContent("not encrypted");
    expect(cautions).toHaveTextContent("The site is evil.example");
  });

  it("reports the decision only: approve or reject, never a URL", async () => {
    const user = userEvent.setup();
    const onDecide = vi.fn();
    renderWithProviders(<ApprovalCard approval={makeApproval()} onDecide={onDecide} />);

    await user.click(screen.getByRole("button", { name: "Approve and open this link" }));
    await user.click(screen.getByRole("button", { name: "Decline" }));

    expect(onDecide.mock.calls).toEqual([["approve"], ["reject"]]);
  });

  it("builds a decision body of exactly the approval id and the decision", () => {
    const body = approvalDecisionBody("apr-000000000000000000000001", "approve");
    expect(body).toEqual({ approval_id: "apr-000000000000000000000001", decision: "approve" });
    expect(Object.keys(body).sort()).toEqual(["approval_id", "decision"]);
  });

  it("disables both buttons while a decision is being sent and shows a send error", () => {
    renderWithProviders(
      <ApprovalCard
        approval={makeApproval()}
        onDecide={vi.fn()}
        deciding="approve"
        error={apiError(0, { code: "network_error", message: "The server can't be reached." })}
      />,
    );
    expect(screen.getByRole("button", { name: "Decline" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("The server can't be reached.");
  });
});

describe("ApprovalCard: a change to the board", () => {
  it("shows which card and the change from the current stage to the new one", async () => {
    serveApi({
      "GET /api/v1/jobs/{job_id}": () => ({
        id: 3,
        title: "Junior AI Engineer",
        company: "Lumen Health",
        company_known: true,
        status: "saved",
        stage: "not_started",
        waiting_for_you: false,
      }),
    });
    renderWithProviders(
      <ApprovalCard approval={makeApproval([trackerAction()])} onDecide={vi.fn()} />,
    );
    const card = screen.getByRole("region", { name: "The copilot wants to change your board" });
    expect(card).toHaveAttribute("data-kind", "tracker_update");
    expect(card).toHaveTextContent("Job #3 (Junior AI Engineer at Lumen Health): move to Applied");

    const change = within(card).getByTestId("approval-change");
    await waitFor(() => expect(change).toHaveTextContent("Junior AI Engineer at Lumen Health"));
    expect(change).toHaveTextContent("(job #3)");
    // From → to, as words (the badges carry text, not only colour).
    expect(change).toHaveTextContent(/from\s*Saved\s*to\s*Applied/);
    expect(within(card).getByRole("button", { name: "Approve this change" })).toBeEnabled();
    expect(within(card).getByRole("button", { name: "Decline" })).toBeEnabled();
    expect(card).toHaveTextContent("Nothing on the board changes if you decline.");
  });

  it("shows a note and a next action as plain text, and says when the card is unknown", async () => {
    serveApi({}); // the job is not found
    renderWithProviders(
      <ApprovalCard
        approval={makeApproval([
          trackerAction({
            summary: 'Job #9 (not found): add the note "<b>call</b> them"',
            args: { job_id: 9, note: "<b>call</b> them", next_action: "Send thank-you mail" },
          }),
        ])}
        onDecide={vi.fn()}
      />,
    );
    const change = screen.getByTestId("approval-change");
    await waitFor(() => expect(change).toHaveTextContent("not found on your board"));
    expect(change).toHaveTextContent("Note to add<b>call</b> them");
    expect(change).toHaveTextContent("Next actionSend thank-you mail");
    expect(change.querySelector("b")).toBeNull();
  });

  it("lists several waiting actions under one decision", () => {
    serveApi({});
    renderWithProviders(
      <ApprovalCard approval={makeApproval([urlAction(), trackerAction()])} onDecide={vi.fn()} />,
    );
    const card = screen.getByRole("region", { name: "The copilot wants to do 2 things" });
    expect(card).toHaveTextContent("Your decision covers everything listed here.");
    expect(within(card).getByRole("button", { name: "Approve all 2" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Decline all" })).toBeInTheDocument();
    expect(within(card).getByTestId("approval-url").textContent).toBe(MODEL_URL);
  });
});
