import { describe, expect, it } from "vitest";

import { deriveSteps, isRunningMessage, stepTopic } from "./steps";

describe("stepTopic", () => {
  it("is the text before the first ': ', without an ellipsis", () => {
    expect(stepTopic("Searched your documents: evidence for 9 requirements")).toBe(
      "Searched your documents",
    );
    expect(stepTopic("Reading the job posting…")).toBe("Reading the job posting");
    expect(stepTopic("Saved")).toBe("Saved");
  });
});

describe("isRunningMessage", () => {
  it("recognises both kinds of ellipsis", () => {
    expect(isRunningMessage("Scoring your answer…")).toBe(true);
    expect(isRunningMessage("Scoring your answer...")).toBe(true);
    expect(isRunningMessage("Scored your answer: 4/5")).toBe(false);
  });
});

describe("deriveSteps", () => {
  it("shows a waiting step for a queued run", () => {
    expect(deriveSteps({ status: "queued", progress: [], error_message: null })).toEqual([
      { key: "current", label: "Waiting to start", state: "waiting" },
    ]);
  });

  it("shows finished steps and the one that is running", () => {
    const steps = deriveSteps({
      status: "running",
      progress: [
        "Reading the job posting…",
        "Read the job posting: Android Engineer",
        "Searching your documents…",
      ],
      error_message: null,
    });
    expect(steps).toEqual([
      {
        key: "done:Read the job posting",
        label: "Read the job posting: Android Engineer",
        state: "done",
      },
      { key: "current", label: "Searching your documents", state: "running" },
    ]);
  });

  it("updates a finished line with the same topic instead of adding one", () => {
    const steps = deriveSteps({
      status: "running",
      progress: [
        "Searched your documents: evidence for 7 requirements",
        "Searched your documents: evidence for 9 requirements",
      ],
      error_message: null,
    });
    expect(steps.filter((s) => s.state === "done")).toEqual([
      {
        key: "done:Searched your documents",
        label: "Searched your documents: evidence for 9 requirements",
        state: "done",
      },
    ]);
  });

  it("keeps finished steps after a failure and puts the message on the step that failed", () => {
    const steps = deriveSteps({
      status: "failed",
      progress: ["Read the job posting: Android Engineer", "Scoring the fit…"],
      error_message: "The AI service is busy, please retry.",
    });
    expect(steps).toEqual([
      {
        key: "done:Read the job posting",
        label: "Read the job posting: Android Engineer",
        state: "done",
      },
      {
        key: "current",
        label: "Scoring the fit",
        state: "failed",
        error: "The AI service is busy, please retry.",
      },
    ]);
  });

  it("names the failed step even when no running message was reported", () => {
    const afterSteps = deriveSteps({
      status: "failed",
      progress: ["Read the job posting: Android Engineer"],
      error_message: null,
    });
    expect(afterSteps.at(-1)).toMatchObject({ label: "Next step", state: "failed" });
    expect(afterSteps.at(-1)?.error).toBeTruthy();

    const atStart = deriveSteps({ status: "failed", progress: [], error_message: "Nope." });
    expect(atStart).toEqual([
      { key: "current", label: "Getting started", state: "failed", error: "Nope." },
    ]);
  });

  it("marks an interrupted run's open step as interrupted", () => {
    const steps = deriveSteps({
      status: "interrupted",
      progress: ["Writing your drafts…"],
      error_message: "The server restarted while this was running.",
    });
    expect(steps).toEqual([
      {
        key: "current",
        label: "Writing your drafts",
        state: "interrupted",
        error: "The server restarted while this was running.",
      },
    ]);
  });

  it("turns a still-open step into a finished one when the run succeeded", () => {
    const steps = deriveSteps({
      status: "succeeded",
      progress: ["Read the job posting: Android Engineer", "Saving…"],
      error_message: null,
    });
    expect(steps.map((s) => s.state)).toEqual(["done", "done"]);
    expect(steps.at(-1)?.label).toBe("Saving");
  });
});
