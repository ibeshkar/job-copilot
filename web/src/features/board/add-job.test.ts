import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";

import {
  addJobRequest,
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
