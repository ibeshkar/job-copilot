import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DRAFT_AUTOSAVE_DELAY_MS } from "@/hooks";
import { apiError } from "@/test/fixtures";

import { claimsDraftKey, ClaimReview, type ClaimReviewProps } from "./ClaimReview";
import { CLAIMS, JOB_ID, renderSignedIn, TEST_USER } from "./testing";
import type { ClaimDecision, ClaimView } from "./types";

function show(overrides: Partial<ClaimReviewProps> = {}) {
  const onSubmit = vi.fn<(decisions: ClaimDecision[]) => void>();
  const view = renderSignedIn(
    <ClaimReview
      jobId={JOB_ID}
      claims={CLAIMS}
      pending
      busy={false}
      submitting={false}
      error={null}
      onSubmit={onSubmit}
      {...overrides}
    />,
  );
  return { onSubmit, view };
}

function claim(id: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[data-claim-id="${id}"]`);
  if (!found) throw new Error(`No claim ${id} on the page`);
  return found;
}

function decision(id: string, name: "Approve" | "Edit" | "Reject"): HTMLElement {
  return within(claim(id)).getByRole("radio", { name });
}

afterEach(() => {
  vi.useRealTimers();
});

describe("ClaimReview — reviewing", () => {
  it("lists each claim with its evidence; a claim without evidence starts rejected", () => {
    show();
    expect(screen.getByText("Only approved claims go into your letter")).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Claims to review" }))
        .getAllByRole("listitem")
        .filter((item) => item.hasAttribute("data-claim-id")),
    ).toHaveLength(3);

    const backed = claim("C1");
    expect(within(backed).getByText("Backed by your documents")).toBeInTheDocument();
    expect(within(backed).getByRole("list", { name: "Evidence for claim C1" })).toHaveTextContent(
      "Built data pipelines in Python for three years.",
    );
    expect(decision("C1", "Approve")).toBeChecked();

    const unbacked = claim("C3");
    expect(within(unbacked).getByText("No evidence found")).toBeInTheDocument();
    expect(unbacked).toHaveTextContent("Nothing in your documents backs this.");
    expect(decision("C3", "Reject")).toBeChecked();
    expect(unbacked).toHaveTextContent("Rejected: this will not appear in your drafts.");

    expect(screen.getByTestId("claim-counter")).toHaveTextContent(
      "2 of 3 claims will be used in your drafts.",
    );
  });

  it("approve, edit and reject: the original stays visible and only kept claims are sent", async () => {
    const user = userEvent.setup();
    const { onSubmit } = show();

    await user.click(decision("C1", "Edit"));
    const wording = within(claim("C1")).getByRole("textbox", { name: "Your wording for claim 1" });
    expect(wording).toHaveValue("Three years of professional Python experience.");
    await user.clear(wording);
    await user.type(wording, "Two years of professional Python experience.");
    // The original wording is still on screen next to the correction.
    expect(within(claim("C1")).getByTestId("claim-original")).toHaveTextContent(
      "Original: Three years of professional Python experience.",
    );

    await user.click(decision("C2", "Reject"));
    await user.click(decision("C3", "Approve"));
    expect(screen.getByTestId("claim-counter")).toHaveTextContent("2 of 3 claims");

    await user.click(screen.getByRole("button", { name: "Write my drafts from 2 claims" }));
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith([
      { id: "C1", action: "edit", text: "Two years of professional Python experience." },
      { id: "C2", action: "reject" },
      { id: "C3", action: "approve" },
    ]);
  });

  it("can be reviewed with the keyboard alone", async () => {
    const user = userEvent.setup();
    const { onSubmit } = show();
    const focusOn = async (target: HTMLElement): Promise<void> => {
      for (let presses = 0; presses < 40 && document.activeElement !== target; presses += 1) {
        await user.tab();
      }
      expect(target).toHaveFocus();
    };

    // One tab stop per claim; the arrow keys move between approve, edit and reject.
    await focusOn(decision("C1", "Approve"));
    await user.keyboard("{ArrowRight}");
    expect(decision("C1", "Edit")).toBeChecked();
    await user.tab();
    const wording = within(claim("C1")).getByRole("textbox", { name: "Your wording for claim 1" });
    expect(wording).toHaveFocus();
    // Tabbing into a field selects its text (as browsers do); End keeps the original wording.
    await user.keyboard("{End} In production.");

    await focusOn(decision("C2", "Approve"));
    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(decision("C2", "Reject")).toBeChecked();

    await focusOn(screen.getByRole("button", { name: "Write my drafts from 1 claim" }));
    await user.keyboard("{Enter}");
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith([
      {
        id: "C1",
        action: "edit",
        text: "Three years of professional Python experience. In production.",
      },
      { id: "C2", action: "reject" },
      { id: "C3", action: "reject" },
    ]);
  });

  it("does not send an empty correction or an empty selection", async () => {
    const user = userEvent.setup();
    const { onSubmit } = show();
    await user.click(decision("C1", "Edit"));
    await user.clear(within(claim("C1")).getByRole("textbox"));
    expect(within(claim("C1")).getByText("Write the claim, or reject it.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Write my drafts/ })).toBeDisabled();

    await user.click(decision("C1", "Reject"));
    await user.click(decision("C2", "Reject"));
    expect(screen.getByTestId("claim-counter")).toHaveTextContent("0 of 3 claims");
    expect(screen.getByText(/Keep at least one claim/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Write my drafts from 0 claims" })).toBeDisabled();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("bulk actions change only the claims they name", async () => {
    const user = userEvent.setup();
    show();
    await user.click(decision("C1", "Reject"));
    await user.click(decision("C3", "Approve"));
    await user.click(screen.getByRole("button", { name: "Approve all backed claims" }));
    expect(decision("C1", "Approve")).toBeChecked();
    expect(decision("C3", "Approve")).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Reject all claims without evidence" }));
    expect(decision("C3", "Reject")).toBeChecked();
    expect(decision("C2", "Approve")).toBeChecked();
  });

  it("shows the server's message at the claim it is about", () => {
    show({
      error: apiError(422, {
        code: "invalid_input",
        message: "Please check your input.",
        fields: { "decisions.C2": "This claim is no longer part of the review." },
      }),
    });
    expect(within(claim("C2")).getByRole("alert")).toHaveTextContent(
      "This claim is no longer part of the review.",
    );
  });

  it("disables everything while the drafts are being written", () => {
    show({ busy: true });
    expect(decision("C1", "Reject")).toBeDisabled();
    expect(screen.getByRole("button", { name: /Write my drafts/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve all backed claims" })).toBeDisabled();
  });
});

describe("ClaimReview — choices survive a refresh", () => {
  it("stores unsent choices in this browser and restores them with a notice", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const first = show();
    await user.click(decision("C2", "Reject"));
    act(() => {
      vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS + 50);
    });
    const key = claimsDraftKey(TEST_USER.id, JOB_ID, CLAIMS);
    expect(window.localStorage.getItem(key)).toContain('"C2":{"action":"reject"');
    first.view.unmount();

    show();
    expect(await screen.findByTestId("claims-restored")).toHaveTextContent(
      /Your unsent choices from .* were restored/,
    );
    expect(decision("C2", "Reject")).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Start over" }));
    expect(decision("C2", "Approve")).toBeChecked();
    expect(screen.queryByTestId("claims-restored")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(key)).toBeNull();
  });

  it("never applies stored choices to claims with other wording", () => {
    const reworded: ClaimView[] = CLAIMS.map((item) =>
      item.id === "C2" ? { ...item, text: "Shipped DocuMind to 200 users." } : item,
    );
    expect(claimsDraftKey(TEST_USER.id, JOB_ID, reworded)).not.toBe(
      claimsDraftKey(TEST_USER.id, JOB_ID, CLAIMS),
    );
    window.localStorage.setItem(
      claimsDraftKey(TEST_USER.id, JOB_ID, CLAIMS),
      JSON.stringify({
        savedAt: "2026-12-02T08:00:00Z",
        value: {
          C1: { action: "approve", text: CLAIMS[0]?.text },
          C2: { action: "reject", text: CLAIMS[1]?.text },
          C3: { action: "reject", text: CLAIMS[2]?.text },
        },
      }),
    );
    show({ claims: reworded });
    expect(screen.queryByTestId("claims-restored")).not.toBeInTheDocument();
    expect(decision("C2", "Approve")).toBeChecked();
  });
});

describe("ClaimReview — after the review", () => {
  const reviewed: ClaimView[] = [
    { ...CLAIMS[0]!, user_decision: "approved", kept: true },
    { ...CLAIMS[1]!, user_decision: "removed", kept: false },
    { ...CLAIMS[2]!, text: "Mentored two engineers.", user_decision: "edited", kept: true },
  ];

  it("shows each decision, which claims are used, and the facts that were remembered", () => {
    window.localStorage.setItem(claimsDraftKey(TEST_USER.id, JOB_ID, reviewed), "{}");
    show({ pending: false, claims: reviewed, newFacts: ["Mentored two engineers."] });

    expect(
      screen.getByText(
        "Your decisions at the claim review: 2 of 3 claims are used in your drafts.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("claim-form")).not.toBeInTheDocument();
    expect(within(claim("C1")).getByText("Approved")).toBeInTheDocument();
    expect(within(claim("C2")).getByText("Rejected")).toBeInTheDocument();
    expect(claim("C2")).toHaveTextContent("Not used in your drafts.");
    expect(within(claim("C3")).getByText("Edited by you")).toBeInTheDocument();

    const facts = screen.getByTestId("new-facts");
    expect(facts).toHaveTextContent("Mentored two engineers.");
    expect(within(facts).getByRole("link", { name: "What I know about you" })).toHaveAttribute(
      "href",
      "/memory",
    );
    // The choices kept in this browser are gone once the decisions were sent.
    expect(window.localStorage.getItem(claimsDraftKey(TEST_USER.id, JOB_ID, reviewed))).toBeNull();
  });
});
