import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { IDEMPOTENCY_HEADER } from "@/lib/api";
import { apiError, makeRun } from "@/test/fixtures";

import {
  callsTo,
  JOB_ID,
  makeFailure,
  makeSnapshot,
  PATHS,
  renderSignedIn,
  serveApi,
  STAGES,
  startedRun,
  workspaceRoutes,
  type FakeCall,
} from "./testing";
import type { Snapshot } from "./types";
import { NO_ACTIONS } from "./types";
import { WorkspaceView } from "./WorkspaceView";

function open(snapshot: Snapshot | (() => Snapshot), extra = {}): FakeCall[] {
  const calls = serveApi(workspaceRoutes(snapshot, extra));
  renderSignedIn(<WorkspaceView jobId={JOB_ID} />);
  return calls;
}

async function ready(): Promise<void> {
  await screen.findByRole("heading", { level: 1, name: "Junior AI Engineer" });
}

/** Calls that change something. The letter preview is a POST but saves nothing. */
function writes(calls: FakeCall[]): FakeCall[] {
  return calls.filter((call) => call.method !== "GET" && call.path !== PATHS.preview);
}

function step(name: string): HTMLElement {
  return screen.getByRole("button", { name: new RegExp(`^Step \\d:\\s*${name}`) });
}

describe("WorkspaceView — the page is the snapshot", () => {
  it.each(Object.keys(STAGES) as (keyof typeof STAGES)[])(
    "opening the page at %s starts nothing",
    async (stage) => {
      const calls = open(STAGES[stage]());
      await ready();
      // Let the first effects and polls settle.
      await waitFor(() => expect(callsTo(calls, "GET", PATHS.workflow).length).toBeGreaterThan(0));
      expect(writes(calls)).toEqual([]);
    },
  );

  it("shows the header: title, employer, board stage, links back and to the posting", async () => {
    open(STAGES.fitReview());
    await ready();
    expect(screen.getByText("Lumen Health")).toBeInTheDocument();
    expect(screen.getByText("Berlin, Germany")).toBeInTheDocument();
    expect(screen.getByText("Saved")).toBeInTheDocument();
    expect(screen.getAllByText("Needs your review").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Back to board" })).toHaveAttribute("href", "/board");
    expect(screen.getByRole("link", { name: "Interview practice" })).toHaveAttribute(
      "href",
      `/board/${JOB_ID}/interview`,
    );
    const posting = await screen.findByRole("link", { name: /Original posting/ });
    expect(posting).toHaveAttribute("href", "https://jobs.example.com/postings/42");
    expect(posting).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("says that a job does not exist instead of showing an error", async () => {
    serveApi({});
    renderSignedIn(<WorkspaceView jobId={99} />);
    expect(
      await screen.findByRole("heading", { name: "This job doesn't exist" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to board" })).toBeInTheDocument();
  });
});

describe("nothing started", () => {
  it("explains the fit check and starts it once, with an idempotency key", async () => {
    const user = userEvent.setup();
    let snapshot = STAGES.notStarted();
    const run = startedRun();
    const calls = open(() => snapshot, {
      [`POST ${PATHS.start}`]: () => {
        snapshot = { ...snapshot, latest_run: run };
        return run;
      },
    });
    await ready();

    expect(screen.getByRole("heading", { name: "Check your fit for this job" })).toBeVisible();
    expect(screen.getByText(/Searches your own documents/)).toBeInTheDocument();
    expect(step("Posting")).toHaveAttribute("aria-current", "step");
    expect(step("Fit review")).toBeDisabled();

    const start = screen.getByRole("button", { name: "Check my fit" });
    await waitFor(() => expect(start).toBeEnabled());
    await user.click(start);

    const posts = await waitFor(() => {
      const found = callsTo(calls, "POST", PATHS.start);
      expect(found).toHaveLength(1);
      return found;
    });
    expect(posts[0]?.body).toEqual({ restart: false });
    expect(posts[0]?.params?.header?.[IDEMPOTENCY_HEADER]).toMatch(/^[0-9a-f-]{36}$/);

    // The running step is shown, and the button can't start a second run.
    const progress = await screen.findByRole("region", { name: "Checking your fit" });
    expect(within(progress).getByText(/Reading the posting/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check my fit" })).toBeDisabled();
    expect(screen.getByTestId("next-hint")).toHaveTextContent(/updates by itself/);
  });

  it("says that the profile or documents are missing and links to where to add them", async () => {
    open(STAGES.notStarted(), {
      [`GET ${PATHS.onboarding}`]: () => ({
        is_ready: false,
        message: "Upload your CV first.",
        next_step: "documents",
      }),
    });
    await ready();
    const notice = await screen.findByTestId("setup-notice");
    expect(notice).toHaveTextContent("Upload your CV first.");
    expect(
      within(notice).getByRole("link", { name: "Add your profile and documents" }),
    ).toHaveAttribute("href", "/welcome");
    expect(screen.getByRole("button", { name: "Check my fit" })).toBeDisabled();
  });

  it("shows the server's refusal when the setup is incomplete after all", async () => {
    const user = userEvent.setup();
    open(STAGES.notStarted(), {
      [`POST ${PATHS.start}`]: () => {
        throw apiError(409, {
          code: "setup_incomplete",
          message: "Please set up your profile and upload your CV first.",
        });
      },
    });
    await ready();
    const start = screen.getByRole("button", { name: "Check my fit" });
    await waitFor(() => expect(start).toBeEnabled());
    await user.click(start);
    const notice = await screen.findByTestId("setup-notice");
    expect(notice).toHaveTextContent("Please set up your profile and upload your CV first.");
    expect(within(notice).getByRole("link")).toHaveAttribute("href", "/welcome");
  });
});

describe("running", () => {
  it("resumes the view of a run that is already working, without starting another", async () => {
    const calls = open(STAGES.running());
    await ready();
    const progress = await screen.findByRole("region", { name: "Checking your fit" });
    expect(progress).toHaveAttribute("aria-busy", "true");
    expect(progress).toHaveAttribute("data-run-id", "run-live");
    expect(within(progress).getByText(/Read the posting: Junior AI Engineer/)).toBeInTheDocument();
    expect(within(progress).getByText(/Extracting the requirements/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check my fit" })).toBeDisabled();
    expect(writes(calls)).toEqual([]);
  });
});

describe("moving on", () => {
  it("sends the fit decision, then shows the claims, moves focus there and announces it", async () => {
    const user = userEvent.setup();
    let snapshot: Snapshot = STAGES.fitReview();
    const run = makeRun({ id: "run-fit", kind: "fit_review", status: "running" });
    const calls = open(() => snapshot, {
      [`POST ${PATHS.fitReview}`]: () => {
        // The step is short: by the first poll it has finished and the stage has moved on.
        snapshot = {
          ...STAGES.claimReview(),
          latest_run: { ...run, status: "succeeded", progress: ["Planned 3 claims"] },
        };
        return run;
      },
    });
    await ready();
    await user.click(screen.getByRole("button", { name: "Continue to claim review" }));

    const heading = await screen.findByRole("heading", { level: 2, name: "Your claims" });
    expect(callsTo(calls, "POST", PATHS.fitReview)[0]?.body).toEqual({ action: "continue" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByText("Your claims are ready to review.")).toBeInTheDocument();
    expect(step("Your claims")).toHaveAttribute("aria-current", "step");
    // Finished work stays one click away.
    await user.click(step("Fit review"));
    expect(screen.getByRole("heading", { level: 2, name: "Fit review" })).toBeInTheDocument();
    expect(screen.getByTestId("fit-decision-taken")).toHaveTextContent(/chose to continue/);
  });

  it("shows the run that is working instead of an error when the API answers busy", async () => {
    const user = userEvent.setup();
    let snapshot: Snapshot = STAGES.fitReview();
    const working = makeRun({
      id: "run-other",
      kind: "fit_review",
      subject: `job:${JOB_ID}`,
      status: "running",
      progress: ["Searching your documents…"],
    });
    open(() => snapshot, {
      [`POST ${PATHS.fitReview}`]: () => {
        snapshot = { ...snapshot, latest_run: working };
        throw apiError(409, {
          code: "busy",
          message: "I'm still working on the previous step. Please wait for it to finish.",
          retryable: true,
        });
      },
    });
    await ready();
    await user.click(screen.getByRole("button", { name: "Continue to claim review" }));

    expect(await screen.findByTestId("busy-notice")).toHaveTextContent(
      "Still working on the previous step",
    );
    const progress = await screen.findByRole("region", { name: "Applying your fit decision" });
    expect(progress).toHaveAttribute("data-run-id", "run-other");
    expect(within(progress).getByText(/Searching your documents/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue to claim review" })).toBeDisabled();
  });
});

describe("failure and recovery", () => {
  it("retryable: names the failed step, keeps what is saved, and retries beside that step", async () => {
    const user = userEvent.setup();
    let snapshot: Snapshot = STAGES.failedRetryable();
    const retry = startedRun({
      id: "run-retry",
      kind: "retry",
      progress: ["Extracting the requirements…"],
    });
    const calls = open(() => snapshot, {
      [`POST ${PATHS.retry}`]: () => {
        snapshot = { ...snapshot, latest_run: retry };
        return retry;
      },
    });
    await ready();

    const panel = await screen.findByTestId("failure-panel");
    expect(panel).toHaveAttribute("data-error-code", "ai_service_unavailable");
    expect(
      within(panel).getByRole("heading", { name: "The AI service wasn't available" }),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Failed")).toBeInTheDocument();
    // The finished step stays; the failed one carries the API's message and the retry.
    expect(within(panel).getByText(/Posting read/)).toBeInTheDocument();
    const failed = within(panel).getByTestId("run-failure");
    expect(failed.closest("li")).toHaveTextContent("Extracting the requirements");
    expect(failed).toHaveTextContent("The AI service is busy, please retry.");
    expect(within(panel).getByText(/Nothing runs or is saved twice/)).toBeInTheDocument();

    await user.click(within(failed).getByRole("button", { name: "Continue from this step" }));
    await waitFor(() => expect(callsTo(calls, "POST", PATHS.retry)).toHaveLength(1));
    expect(
      callsTo(calls, "POST", PATHS.retry)[0]?.params?.header?.[IDEMPOTENCY_HEADER],
    ).toBeTruthy();
    expect(callsTo(calls, "POST", PATHS.start)).toHaveLength(0);
    // The failure gives way to the live progress of the retry.
    expect(await screen.findByRole("region", { name: /Resuming/ })).toBeInTheDocument();
    expect(screen.queryByTestId("failure-panel")).not.toBeInTheDocument();
  });

  it("not retryable: no retry beside the step; the posting section offers a restart", async () => {
    const user = userEvent.setup();
    const calls = open(STAGES.failedNotRetryable(), {
      [`POST ${PATHS.start}`]: () => startedRun(),
    });
    await ready();

    const panel = await screen.findByTestId("failure-panel");
    expect(
      within(panel).getByRole("heading", { name: "This posting couldn't be processed" }),
    ).toBeInTheDocument();
    const failed = within(panel).getByTestId("run-failure");
    expect(failed).toHaveTextContent("This doesn't look like a job posting.");
    expect(within(panel).queryByRole("button")).not.toBeInTheDocument();
    expect(within(panel).getByText(/unlikely to help/)).toBeInTheDocument();

    const restart = screen.getByRole("button", { name: "Check again from the start" });
    await waitFor(() => expect(restart).toBeEnabled());
    await user.click(restart);
    await waitFor(() => expect(callsTo(calls, "POST", PATHS.start)).toHaveLength(1));
    expect(callsTo(calls, "POST", PATHS.start)[0]?.body).toEqual({ restart: true });
  });

  it("interrupted by a restart with the review still open: asks to send the decision again", async () => {
    const calls = open(STAGES.interrupted());
    await ready();
    const panel = await screen.findByTestId("failure-panel");
    expect(
      within(panel).getByRole("heading", { name: "The server restarted while this was running" }),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Interrupted")).toBeInTheDocument();
    expect(within(panel).getByText(/Your review is still open/)).toBeInTheDocument();
    expect(within(panel).queryByRole("button")).not.toBeInTheDocument();
    // The open review is right below, ready to be answered again.
    expect(screen.getByRole("button", { name: "Continue to claim review" })).toBeEnabled();
    expect(writes(calls)).toEqual([]);
  });

  it("interrupted mid-run: offers Resume beside the step", async () => {
    const user = userEvent.setup();
    const snapshot = makeSnapshot({
      stage: "interrupted",
      last_failure: makeFailure({
        error_code: "interrupted",
        message: "This was interrupted by a restart. Please try again.",
        failed_step: "Writing the drafts",
        preserved: ["Posting read", "3 claims planned"],
      }),
      can: { ...NO_ACTIONS, retry: true },
    });
    const calls = open(snapshot, { [`POST ${PATHS.retry}`]: () => startedRun({ kind: "retry" }) });
    await ready();
    const failed = await screen.findByTestId("run-failure");
    expect(failed.closest("li")).toHaveTextContent("Writing the drafts");
    expect(screen.getByText(/3 claims planned/)).toBeInTheDocument();
    await user.click(within(failed).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(callsTo(calls, "POST", PATHS.retry)).toHaveLength(1));
  });

  it.each([
    ["budget_exceeded", "The spending limit for this step was reached"],
    ["deadline_exceeded", "This took too long and was stopped"],
    ["ai_rate_limited", "The AI service is limiting requests right now"],
  ])("explains %s with the API's message next to it", async (code, title) => {
    const snapshot = makeSnapshot({
      stage: "interrupted",
      last_failure: makeFailure({ error_code: code, message: `Server message for ${code}.` }),
      can: { ...NO_ACTIONS, retry: true },
    });
    open(snapshot);
    await ready();
    const panel = await screen.findByTestId("failure-panel");
    expect(within(panel).getByRole("heading", { name: title })).toBeInTheDocument();
    expect(within(panel).getByTestId("run-failure")).toHaveTextContent(
      `Server message for ${code}.`,
    );
    expect(within(panel).getByRole("button", { name: "Continue from this step" })).toBeEnabled();
  });

  it("a setup failure that retrying can't fix links to settings and keeps retry out of the step", async () => {
    const snapshot = makeSnapshot({
      stage: "interrupted",
      last_failure: makeFailure({
        error_code: "ai_auth_failed",
        message: "The AI key was rejected.",
        retryable: false,
      }),
      can: { ...NO_ACTIONS, retry: true },
    });
    open(snapshot);
    await ready();
    const panel = await screen.findByTestId("failure-panel");
    expect(within(panel).getByTestId("run-failure").querySelector("button")).toBeNull();
    expect(within(panel).getByRole("link", { name: "Open settings" })).toHaveAttribute(
      "href",
      "/settings",
    );
    // Still reachable after the cause is fixed, but not presented as "just retry".
    expect(within(panel).getByRole("button", { name: "Continue from this step" })).toBeEnabled();
    expect(within(panel).getByText(/Fix the cause first/)).toBeInTheDocument();
  });
});

describe("stages with drafts", () => {
  it.each([
    ["draftChecked", "passed", "Fact-checked"],
    ["draftIssues", "issues", "Fact check: 1 statement needs your attention"],
    ["draftNotFactChecked", "unavailable", "Not fact-checked — needs your review"],
  ] as const)("%s shows the fact-check state %s", async (stage, status, title) => {
    open(STAGES[stage]());
    await ready();
    const notice = await screen.findByTestId("fact-check");
    expect(notice).toHaveAttribute("data-status", status);
    expect(within(notice).getByText(title)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Your drafts" })).toBeInTheDocument();
  });

  it("approved: the approved revision is identifiable at a glance", async () => {
    open(STAGES.approved());
    await ready();
    expect(await screen.findByTestId("approval-badge")).toHaveTextContent("Approved · revision 2");
    expect(screen.getAllByText("Done").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Download final PDF" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Mark as applied with this letter" })).toBeEnabled();
  });

  it("edited after approval: names both revisions and withholds what relies on approval", async () => {
    open(STAGES.editedAfterApproval());
    await ready();
    const state = await screen.findByTestId("approval-state");
    expect(state).toHaveTextContent(
      "You edited after approving — revision 2 is approved, revision 3 needs review.",
    );
    expect(screen.getByTestId("approval-badge")).toHaveTextContent(
      "Needs review · revision 2 is the approved one",
    );
    expect(screen.queryByRole("button", { name: /Download final/ })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Mark as applied with this letter" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve revision 3" })).toBeEnabled();
    expect(screen.getAllByText("Needs your review").length).toBeGreaterThan(0);
  });
});
