import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";

import {
  addJobRequest,
  appliedDateField,
  EMPTY_ADD_JOB,
  JOB_TEXT_MAX_CHARS,
  JOB_TEXT_MIN_CHARS,
  looksLikeLink,
  mapAddJobError,
  validateAddJob,
  type AddJobValues,
} from "./add-job";

const POSTING = "Senior Data Analyst at Lumen Health. ".repeat(10);

function values(patch: Partial<AddJobValues>): AddJobValues {
  return { ...EMPTY_ADD_JOB, ...patch };
}

describe("validateAddJob", () => {
  it("accepts a pasted posting, with or without a link", () => {
    expect(validateAddJob(values({ text: POSTING }))).toEqual({});
    expect(validateAddJob(values({ text: POSTING, url: "https://example.com/jobs/1" }))).toEqual(
      {},
    );
  });

  it("asks for the text when nothing was pasted", () => {
    expect(validateAddJob(values({ text: "   " })).text).toMatch(/Paste the job posting/);
  });

  it("says how short a too short text is", () => {
    const message = validateAddJob(values({ text: "Analyst wanted." })).text;
    expect(message).toContain(`15 of at least ${JOB_TEXT_MIN_CHARS}`);
  });

  it("refuses a text that is longer than the server accepts", () => {
    const message = validateAddJob(values({ text: "x".repeat(JOB_TEXT_MAX_CHARS + 1) })).text;
    expect(message).toMatch(/too long/);
  });

  it("points a pasted link to the link mode", () => {
    expect(looksLikeLink(" https://example.com/jobs/1 ")).toBe(true);
    expect(looksLikeLink("See https://example.com for details and more text")).toBe(false);
    expect(validateAddJob(values({ text: "https://example.com/jobs/1" })).text).toMatch(
      /Use a link/,
    );
  });

  it("in link mode requires an http(s) link without credentials", () => {
    expect(validateAddJob(values({ mode: "link" })).url).toMatch(/Enter the link/);
    expect(validateAddJob(values({ mode: "link", url: "example.com/job" })).url).toMatch(
      /starting with https/,
    );
    expect(validateAddJob(values({ mode: "link", url: "ftp://example.com/job" })).url).toMatch(
      /Only http/,
    );
    expect(
      validateAddJob(values({ mode: "link", url: "https://user:secret@example.com/job" })).url,
    ).toMatch(/user name or password/);
    expect(validateAddJob(values({ mode: "link", url: "https://example.com/job" }))).toEqual({});
  });

  it("checks the optional link of a pasted posting too", () => {
    expect(validateAddJob(values({ text: POSTING, url: "javascript:alert(1)" })).url).toMatch(
      /Only http/,
    );
  });
});

describe("addJobRequest", () => {
  it("sends the text and keeps the link only as the card's link", () => {
    expect(
      addJobRequest(values({ text: `  ${POSTING} `, url: " https://example.com/jobs/1 " })),
    ).toEqual({
      text: POSTING.trim(),
      url: "https://example.com/jobs/1",
      title: "",
      company: "",
      stage: "saved",
      applied_at: null,
    });
  });

  it("in link mode never sends text that was typed before switching", () => {
    const body = addJobRequest(
      values({
        mode: "link",
        text: POSTING,
        url: "https://example.com/jobs/1",
        title: " Analyst ",
      }),
    );
    expect(body.text).toBeNull();
    expect(body.url).toBe("https://example.com/jobs/1");
    expect(body.title).toBe("Analyst");
  });
});

describe("mapAddJobError", () => {
  it("puts the server's field messages under the matching inputs", () => {
    const error = apiError(422, {
      code: "invalid_input",
      message: "This text is too short to be a job posting.",
      fields: { text: "This text is too short to be a job posting.", company: "Too long." },
    });
    expect(mapAddJobError(error, "text")).toEqual({
      fields: { text: "This text is too short to be a job posting.", company: "Too long." },
      general: null,
    });
  });

  it("moves a message about the missing posting to the link input in link mode", () => {
    const error = apiError(422, {
      code: "invalid_input",
      fields: { text: "Please paste the job posting, or enter a link to it." },
    });
    expect(mapAddJobError(error, "link").fields).toEqual({
      url: "Please paste the job posting, or enter a link to it.",
    });
  });

  it("keeps an error that is not about a field for the form's alert", () => {
    const error = apiError(503, {
      code: "api_unreachable",
      message: "The server can't be reached.",
    });
    const mapped = mapAddJobError(error, "text");
    expect(mapped.fields).toEqual({});
    expect(mapped.general).toBe(error);
  });
});

describe("starting stage", () => {
  const NOW = new Date(2026, 11, 13, 12, 0); // 13 Dec 2026, local time

  it("asks for the date the user applied only where it applies", () => {
    expect(appliedDateField("saved")).toBe("hidden");
    expect(appliedDateField("applied")).toBe("required");
    expect(appliedDateField("interview")).toBe("required");
    expect(appliedDateField("offer")).toBe("required");
    expect(appliedDateField("rejected")).toBe("optional");
  });

  it("needs a typed, not future, date for Applied", () => {
    const applied = (appliedAt: string) =>
      validateAddJob(values({ text: POSTING, stage: "applied", appliedAt }), NOW);
    expect(applied("").applied_at).toBe("Enter the date you applied.");
    expect(applied("2026-12-14").applied_at).toBe("The date you applied can't be in the future.");
    expect(applied("2026-12-13")).toEqual({});
    expect(applied("2026-12-09")).toEqual({});
    // Closing a job never needs a date.
    expect(validateAddJob(values({ text: POSTING, stage: "rejected" }), NOW)).toEqual({});
  });

  it("sends the stage, and the date only where the stage takes one", () => {
    const body = (stage: AddJobValues["stage"]) =>
      addJobRequest(values({ text: POSTING, stage, appliedAt: "2026-12-09" }));
    expect(body("applied")).toMatchObject({ stage: "applied", applied_at: "2026-12-09" });
    expect(body("rejected")).toMatchObject({ stage: "rejected", applied_at: "2026-12-09" });
    // A date left over from switching back to Saved is not sent.
    expect(body("saved")).toMatchObject({ stage: "saved", applied_at: null });
  });

  it("shows the server's message on the date field", () => {
    const error = apiError(422, {
      code: "invalid_input",
      fields: { applied_at: "Enter the date you applied." },
    });
    expect(mapAddJobError(error, "text").fields).toEqual({
      applied_at: "Enter the date you applied.",
    });
  });
});
