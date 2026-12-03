import { describe, expect, it } from "vitest";

import { makeOnboarding } from "../board/testing";

import { fingerprint, joinList, parseList } from "./lists";
import {
  isWizardStepId,
  missingSummary,
  resolveView,
  stepAfter,
  welcomeHref,
  wizardSteps,
} from "./steps";

const fresh = makeOnboarding({
  has_profile: false,
  has_documents: false,
  is_ready: false,
  document_count: 0,
  chunk_count: 0,
  next_step: "profile",
});
const profileOnly = makeOnboarding({
  has_documents: false,
  is_ready: false,
  document_count: 0,
  next_step: "documents",
});
const ready = makeOnboarding();

describe("wizardSteps", () => {
  it("lists the four steps in order with their state from the server", () => {
    const steps = wizardSteps(profileOnly, 0);
    expect(steps.map((step) => [step.number, step.id, step.done, step.required])).toEqual([
      [1, "profile", true, true],
      [2, "documents", false, true],
      [3, "preferences", false, false],
      [4, "job", false, false],
    ]);
  });

  it("marks the first job as done once the board has a card", () => {
    const job = wizardSteps(ready, 2).find((step) => step.id === "job");
    expect(job?.done).toBe(true);
    expect(job?.detail).toBe("2 jobs on your board");
    expect(wizardSteps(ready, 1).find((step) => step.id === "documents")?.detail).toBe(
      "1 document",
    );
  });
});

describe("resolveView", () => {
  it("starts a new user at the profile", () => {
    expect(resolveView(wizardSteps(fresh, 0), null)).toBe("profile");
  });

  it("continues at the first required step that is missing", () => {
    expect(resolveView(wizardSteps(profileOnly, 0), null)).toBe("documents");
  });

  it("offers the optional preferences once, then the first job", () => {
    expect(resolveView(wizardSteps(ready, 0), null)).toBe("preferences");
    expect(resolveView(wizardSteps(makeOnboarding({ has_preferences: true }), 0), null)).toBe(
      "job",
    );
  });

  it("shows the summary when nothing is left to do", () => {
    expect(resolveView(wizardSteps(ready, 1), null)).toBe("summary");
  });

  it("lets a valid ?step= revisit any step, and ignores an unknown one", () => {
    expect(resolveView(wizardSteps(ready, 3), "profile")).toBe("profile");
    expect(resolveView(wizardSteps(fresh, 0), "job")).toBe("job");
    expect(resolveView(wizardSteps(fresh, 0), "nonsense")).toBe("profile");
    expect(resolveView(wizardSteps(fresh, 0), "summary")).toBe("profile");
  });
});

describe("step helpers", () => {
  it("knows the order of the steps", () => {
    expect(stepAfter("profile")).toBe("documents");
    expect(stepAfter("documents")).toBe("preferences");
    expect(stepAfter("preferences")).toBe("job");
    expect(stepAfter("job")).toBeNull();
  });

  it("builds links and recognises step ids", () => {
    expect(welcomeHref()).toBe("/welcome");
    expect(welcomeHref("documents")).toBe("/welcome?step=documents");
    expect(isWizardStepId("job")).toBe(true);
    expect(isWizardStepId("__proto__")).toBe(false);
  });

  it("says in its own words what is missing", () => {
    expect(missingSummary(ready)).toBe("");
    expect(missingSummary(fresh)).toMatch(/profile and your CV/);
    expect(missingSummary(profileOnly)).toMatch(/Add your CV/);
    expect(
      missingSummary(makeOnboarding({ has_profile: false, is_ready: false, next_step: "profile" })),
    ).toMatch(/Add your profile/);
  });
});

describe("list helpers", () => {
  it("splits what people type into a list and joins it back", () => {
    expect(parseList(" Berlin,  Remote (EU) ;Prague\n\n")).toEqual([
      "Berlin",
      "Remote (EU)",
      "Prague",
    ]);
    expect(parseList("  ")).toEqual([]);
    expect(joinList(["a", "b"])).toBe("a, b");
    expect(joinList(null)).toBe("");
  });

  it("fingerprints a saved value: stable, and different after a change", () => {
    const a = fingerprint({ name: "Ada", roles: ["Analyst"] });
    expect(fingerprint({ name: "Ada", roles: ["Analyst"] })).toBe(a);
    expect(fingerprint({ name: "Ada", roles: ["Engineer"] })).not.toBe(a);
    expect(fingerprint(null)).toBe(fingerprint(undefined));
  });
});
