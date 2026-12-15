import { describe, expect, it } from "vitest";

import {
  matchesQuery,
  parseProgress,
  progressLabel,
  searchTutorials,
  TUTORIALS,
  tutorialById,
} from "./tutorials";

describe("the tutorials", () => {
  // P9 adds a sixth: "Get new jobs every day" (2 min), after the five of the Help mockup.
  it("are the five of the Help mockup and the daily-jobs one, with their durations", () => {
    expect(TUTORIALS.map((tutorial) => [tutorial.title, tutorial.minutes])).toEqual([
      ["Save your first job", 2],
      ["Review your CV", 3],
      ["Track an application", 2],
      ["Connect Gmail", 3],
      ["Research a company", 2],
      ["Get new jobs every day", 2],
    ]);
    for (const tutorial of TUTORIALS) {
      expect(tutorial.steps.length).toBeGreaterThanOrEqual(2);
      expect(tutorial.page.href).toMatch(/^\/[a-z]/);
    }
  });
});

describe("search", () => {
  it("matches every word, ignoring case and accents", () => {
    expect(matchesQuery("Connect Gmail", "gmail")).toBe(true);
    expect(matchesQuery("Connect Gmail", "GMAIL connect")).toBe(true);
    expect(matchesQuery("Résumé tips", "resume")).toBe(true);
    expect(matchesQuery("Connect Gmail", "gmail board")).toBe(false);
  });

  it("finds tutorials by title and step headings", () => {
    expect(searchTutorials("").map((t) => t.id)).toHaveLength(6);
    expect(searchTutorials("cv").map((t) => t.id)).toEqual(["review-cv"]);
    // "Undo a mistake" is a step of Track an application; Gmail has "Undo a move".
    expect(searchTutorials("undo").map((t) => t.id)).toEqual([
      "track-application",
      "connect-gmail",
    ]);
    expect(searchTutorials("salary").map((t) => t.id)).toEqual(["research-company"]);
  });
});

describe("progress", () => {
  it("reads stored progress and drops anything unexpected", () => {
    expect(parseProgress(null)).toEqual({});
    expect(parseProgress("not json")).toEqual({});
    expect(parseProgress("[1,2]")).toEqual({});
    expect(
      parseProgress(
        JSON.stringify({
          "save-job": { step: 9, finished: true },
          "review-cv": { step: 1 },
          "connect-gmail": { step: "2" },
          unknown: { step: 0 },
        }),
      ),
    ).toEqual({
      "save-job": { step: 2, finished: true },
      "review-cv": { step: 1, finished: false },
    });
  });

  it("labels each tutorial with its duration, its step or Done", () => {
    const tutorial = tutorialById("save-job")!;
    expect(progressLabel(tutorial, undefined)).toBe("2 min");
    expect(progressLabel(tutorial, { step: 0, finished: false })).toBe("2 min");
    expect(progressLabel(tutorial, { step: 1, finished: false })).toBe("Step 2 of 3");
    expect(progressLabel(tutorial, { step: 2, finished: true })).toBe("Done");
  });
});
