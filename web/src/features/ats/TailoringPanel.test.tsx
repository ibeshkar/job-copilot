import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TailoringPanel } from "./TailoringPanel";
import { makeJob, makeReview, makeSuggestion, makeTailoring, renderAts, serveApi } from "./testing";
import type { CvReview, CvTailoring } from "./types";

function renderPanel(
  props: {
    review?: CvReview;
    jobParam?: string | null;
    listingParam?: string | null;
    comparedJobId?: number | null;
  } = {},
) {
  const onCompare = vi.fn();
  renderAts(
    <TailoringPanel
      review={props.review ?? makeReview()}
      jobParam={props.jobParam ?? null}
      listingParam={props.listingParam ?? null}
      comparedJobId={props.comparedJobId ?? null}
      onCompare={onCompare}
    />,
  );
  return { onCompare };
}

const JOBS = [
  makeJob({ id: 3, listing_id: 12 }),
  makeJob({ id: 4, title: "Analyst", company: "Acme" }),
];

describe("TailoringPanel", () => {
  it("says tailoring is optional and that nothing is added silently", async () => {
    const calls = serveApi({ "GET /api/v1/jobs": () => JOBS });
    renderPanel();
    expect(screen.getByTestId("ats-tailoring-rule")).toHaveTextContent(
      /Nothing is added silently.*“No” adds nothing/,
    );
    await screen.findByLabelText("Job from your board");
    // Nothing is compared until the user asks.
    expect(screen.getByRole("button", { name: "Compare with this job" })).toBeDisabled();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("lets the user pick a board job and compare", async () => {
    serveApi({ "GET /api/v1/jobs": () => JOBS });
    const { onCompare } = renderPanel();
    await userEvent.selectOptions(await screen.findByLabelText("Job from your board"), "4");
    await userEvent.click(screen.getByRole("button", { name: "Compare with this job" }));
    expect(onCompare).toHaveBeenCalledWith(4);
  });

  it("preselects the saved job the page was opened for", async () => {
    serveApi({ "GET /api/v1/jobs": () => JOBS });
    renderPanel({ listingParam: "12" });
    await waitFor(() => expect(screen.getByLabelText("Job from your board")).toHaveValue("3"));
    expect(screen.queryByTestId("ats-job-unresolved")).not.toBeInTheDocument();
  });

  it("explains that a role must be saved to the board first, with a link back to Find jobs", async () => {
    serveApi({ "GET /api/v1/jobs": () => JOBS });
    renderPanel({ listingParam: "77" });
    const notice = await screen.findByTestId("ats-job-unresolved");
    expect(notice).toHaveTextContent("This role is not on your board yet");
    expect(within(notice).getByRole("link", { name: "Back to Find jobs" })).toHaveAttribute(
      "href",
      "/jobs",
    );
    expect(screen.getByLabelText("Job from your board")).toHaveValue("");
  });

  it("offers the way to Find jobs when the board is empty", async () => {
    serveApi({ "GET /api/v1/jobs": () => [] });
    renderPanel();
    expect(await screen.findByRole("heading", { name: "No saved jobs yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Find jobs" })).toHaveAttribute("href", "/jobs");
  });

  it("puts each missing skill as a question and adds nothing by comparing", async () => {
    const calls = serveApi({
      "GET /api/v1/jobs": () => JOBS,
      "POST /api/v1/ats/documents/{document_id}/tailoring": () => makeTailoring(),
    });
    renderPanel({ comparedJobId: 3 });
    const result = await screen.findByTestId("ats-tailoring-result");
    expect(within(result).getByRole("heading", { level: 2 })).toHaveTextContent(
      "Compared with: Senior Data Engineer — Fjordbyte GmbH",
    );
    expect(
      within(
        within(result).getByRole("list", { name: "Named in the posting and already in your CV" }),
      ).getAllByRole("listitem"),
    ).toHaveLength(1);
    const question = within(result).getByRole("group", { name: "Kubernetes" });
    expect(question).toHaveTextContent("Do you have experience with Kubernetes?");
    expect(within(question).getByRole("status")).toHaveTextContent(
      "Not answered. Nothing was added to your CV.",
    );
    expect(
      within(question).getByRole("button", { name: "Yes, I have experience with Kubernetes" }),
    ).toHaveAttribute("aria-pressed", "false");
    // The comparison is the only request that was sent: no edit, no answer.
    expect(calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual([
      "/api/v1/ats/documents/{document_id}/tailoring",
    ]);
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ job_id: 3 });
  });

  it("sends 'yes' with the optional detail; the resulting edit is pending and can be rejected", async () => {
    let tailoring: CvTailoring = makeTailoring();
    const calls = serveApi({
      "GET /api/v1/jobs": () => JOBS,
      "POST /api/v1/ats/documents/{document_id}/tailoring": () => tailoring,
      "POST /api/v1/ats/tailoring-questions/{question_id}/answer": () => {
        const question = {
          ...tailoring.questions[0]!,
          status: "confirmed" as const,
          suggestion_id: 6,
        };
        tailoring = makeTailoring({ questions: [question] });
        return { question, suggestion: null, fact_saved: true };
      },
    });
    const skillEdit = makeSuggestion({
      id: 6,
      category: "tailoring",
      kind: "tailoring",
      source: "user_confirmed",
      title: "Add 'Kubernetes' to your skills",
      original_text: "Docker\nSpark",
      proposed_text: "Docker\nSpark\nKubernetes",
    });
    renderPanel({
      comparedJobId: 3,
      review: makeReview({ suggestions: [makeSuggestion(), skillEdit] }),
    });
    const question = await screen.findByRole("group", { name: "Kubernetes" });
    await userEvent.type(
      within(question).getByLabelText("Where did you use Kubernetes? (optional)"),
      "Two clusters at Nordlicht",
    );
    await userEvent.click(
      within(question).getByRole("button", { name: "Yes, I have experience with Kubernetes" }),
    );

    await waitFor(() =>
      expect(screen.getByRole("group", { name: "Kubernetes" })).toHaveAttribute(
        "data-status",
        "confirmed",
      ),
    );
    expect(calls.find((call) => call.path.endsWith("/answer"))).toMatchObject({
      pathParams: { question_id: 1 },
      body: { has_experience: true, detail: "Two clusters at Nordlicht" },
    });
    const confirmed = screen.getByRole("group", { name: "Kubernetes" });
    expect(confirmed).toHaveTextContent("It is not in your CV until you accept it");
    const edit = within(confirmed).getByRole("article", {
      name: "Add 'Kubernetes' to your skills",
    });
    expect(within(edit).getByText("Needs your decision")).toBeInTheDocument();
    expect(
      within(edit).getByRole("button", {
        name: "Reject change to Add 'Kubernetes' to your skills",
      }),
    ).toBeEnabled();
  });

  it("sends 'no' without a detail and reports that nothing was added", async () => {
    let tailoring: CvTailoring = makeTailoring();
    const calls = serveApi({
      "GET /api/v1/jobs": () => JOBS,
      "POST /api/v1/ats/documents/{document_id}/tailoring": () => tailoring,
      "POST /api/v1/ats/tailoring-questions/{question_id}/answer": () => {
        const question = { ...tailoring.questions[0]!, status: "denied" as const };
        tailoring = makeTailoring({ questions: [question] });
        return { question, suggestion: null, fact_saved: false };
      },
    });
    renderPanel({ comparedJobId: 3 });
    const question = await screen.findByRole("group", { name: "Kubernetes" });
    await userEvent.type(
      within(question).getByLabelText("Where did you use Kubernetes? (optional)"),
      "ignored",
    );
    await userEvent.click(
      within(question).getByRole("button", { name: "No, leave Kubernetes out" }),
    );
    await waitFor(() =>
      expect(
        within(screen.getByRole("group", { name: "Kubernetes" })).getByRole("status"),
      ).toHaveTextContent("You said no. Nothing was added to your CV."),
    );
    expect(calls.find((call) => call.path.endsWith("/answer"))?.body).toEqual({
      has_experience: false,
      detail: "",
    });
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });
});
