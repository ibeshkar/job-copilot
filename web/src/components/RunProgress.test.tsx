import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RunProgress } from "@/components";
import { toRun } from "@/lib/api";
import { apiError, makeRun } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

const PROGRESS = [
  "Reading the job posting…",
  "Read the job posting: Senior Android Engineer",
  "Searching your documents…",
  "Searched your documents: 7 passages",
  "Writing the fit assessment…",
];

describe("RunProgress", () => {
  it("renders nothing without a run", () => {
    const { container } = renderWithProviders(<RunProgress run={null} title="Analysing fit" />);
    expect(container.querySelector("section")).toBeNull();
  });

  it("shows finished and current steps in a polite live region while running", () => {
    renderWithProviders(
      <RunProgress
        run={toRun(makeRun({ status: "running", progress: PROGRESS }))}
        title="Analysing fit"
      />,
    );
    const region = screen.getByRole("region", { name: "Analysing fit" });
    expect(region).toHaveAttribute("aria-busy", "true");
    expect(within(region).getByText("Running")).toBeInTheDocument();

    const list = within(region).getByRole("list");
    expect(list).toHaveAttribute("aria-live", "polite");
    const steps = within(list).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-state"))).toEqual([
      "done",
      "done",
      "running",
    ]);
    expect(steps[0]).toHaveTextContent("Done: Read the job posting: Senior Android Engineer");
    expect(steps[2]).toHaveTextContent("In progress: Writing the fit assessment");
    expect(within(region).queryByRole("button")).toBeNull();
  });

  it("keeps finished steps after a failure and puts the message and Retry beside the failed step", async () => {
    const onRetry = vi.fn();
    const run = toRun(
      makeRun({
        status: "failed",
        progress: PROGRESS,
        error_code: "llm_timeout",
        error_message: "The model took too long to answer.",
        retryable: true,
      }),
    );
    renderWithProviders(<RunProgress run={run} title="Analysing fit" onRetry={onRetry} />);

    const steps = screen.getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-state"))).toEqual([
      "done",
      "done",
      "failed",
    ]);
    // The failure is inside the failed step, not somewhere else on the page.
    const failed = steps[2]!;
    expect(failed).toHaveTextContent("Failed: Writing the fit assessment");
    expect(within(failed).getByText("The model took too long to answer.")).toBeInTheDocument();
    expect(within(steps[0]!).queryByRole("button")).toBeNull();
    await userEvent.click(within(failed).getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("region", { name: "Analysing fit" })).toHaveAttribute(
      "aria-busy",
      "false",
    );
  });

  it("offers no Retry when the failure is not retryable", () => {
    const run = toRun(
      makeRun({
        status: "failed",
        progress: PROGRESS,
        error_message: "Add a CV first.",
        retryable: false,
      }),
    );
    renderWithProviders(<RunProgress run={run} title="Analysing fit" onRetry={() => {}} />);
    expect(screen.getByText("Add a CV first.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows an interrupted run with its finished steps and a way to continue", () => {
    const run = toRun(
      makeRun({ status: "interrupted", progress: PROGRESS.slice(0, 3), retryable: true }),
    );
    renderWithProviders(
      <RunProgress run={run} title="Analysing fit" onRetry={() => {}} retryLabel="Continue" />,
    );
    const steps = screen.getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-state"))).toEqual(["done", "interrupted"]);
    expect(within(steps[1]!).getByRole("button", { name: "Continue" })).toBeInTheDocument();
    expect(screen.getByText("Interrupted")).toBeInTheDocument();
  });

  it("can step aside once the run succeeded", () => {
    const run = toRun(makeRun({ status: "succeeded", progress: PROGRESS }));
    const hidden = renderWithProviders(
      <RunProgress run={run} title="Analysing fit" hideWhenSucceeded />,
    );
    expect(hidden.container.querySelector("section")).toBeNull();
    hidden.unmount();

    renderWithProviders(<RunProgress run={run} title="Analysing fit" />);
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(
      screen.getAllByRole("listitem").every((step) => step.getAttribute("data-state") === "done"),
    ).toBe(true);
  });

  it("says so quietly when progress cannot be checked", () => {
    renderWithProviders(
      <RunProgress
        run={toRun(makeRun({ status: "running", progress: PROGRESS }))}
        title="Analysing fit"
        pollError={apiError(0)}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("the work continues on the server");
  });
});
