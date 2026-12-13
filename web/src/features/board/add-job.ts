// What: the add-job form's rules: what is checked in the browser, the request it becomes, and
//       where an error from the server is shown.
// Why: a fast, specific message before the request; the server checks again and its answer
//      (one message per field) is laid over the same inputs. Pure functions, tested alone.
// Used by: AddJobForm.tsx.

import type { ApiError } from "@/lib/api";
import type { BoardStage } from "@/theme";

import type { JobCreate } from "./api";

/** app/config.py: JOB_TEXT_MIN_CHARS, JOB_TEXT_MAX_CHARS, URL_MAX_CHARS. */
export const JOB_TEXT_MIN_CHARS = 200;
export const JOB_TEXT_MAX_CHARS = 30_000;
export const URL_MAX_CHARS = 2_000;

export type AddJobMode = "text" | "link";

export interface AddJobValues {
  mode: AddJobMode;
  /** The pasted posting. */
  text: string;
  /** The posting's address. In text mode it is only kept as the card's link. */
  url: string;
  title: string;
  company: string;
  /** The column the card starts in. */
  stage: BoardStage;
  /** "2026-12-09": the day the user applied, as typed (an <input type="date"> value). */
  appliedAt: string;
}

export const EMPTY_ADD_JOB: AddJobValues = {
  mode: "text",
  text: "",
  url: "",
  title: "",
  company: "",
  stage: "saved",
  appliedAt: "",
};

export type AddJobField = "text" | "url" | "title" | "company" | "stage" | "applied_at";

/** Stages only reached after applying: the date the user applied is required there. */
export const STAGES_AFTER_APPLYING: readonly BoardStage[] = ["applied", "interview", "offer"];

/** Whether the "Date you applied" field is shown, and whether it must be filled in. */
export function appliedDateField(stage: BoardStage): "hidden" | "optional" | "required" {
  if (STAGES_AFTER_APPLYING.includes(stage)) return "required";
  return stage === "rejected" ? "optional" : "hidden";
}

/** Today as an <input type="date"> value, in the user's time zone. */
export function todayValue(now: Date = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}
export type AddJobErrors = Partial<Record<AddJobField, string>>;

/** True for text that is nothing but one web address. */
export function looksLikeLink(text: string): boolean {
  return /^(https?:\/\/|www\.)\S+$/i.test(text.trim());
}

function linkProblem(url: string): string | null {
  if (url.length > URL_MAX_CHARS) return "This link is too long.";
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return "Enter the full link, starting with https://";
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Only http:// and https:// links can be used.";
  }
  if (parsed.username || parsed.password)
    return "A link with a user name or password can't be used.";
  return null;
}

/** Problems the browser can see at once. An empty object means "send it". */
export function validateAddJob(values: AddJobValues, now: Date = new Date()): AddJobErrors {
  const errors: AddJobErrors = {};
  const text = values.text.trim();
  const url = values.url.trim();
  if (values.mode === "text") {
    if (!text) errors.text = "Paste the job posting's text.";
    else if (looksLikeLink(text)) {
      errors.text = 'This is a link, not the posting\'s text. Choose "Use a link" instead.';
    } else if (text.length < JOB_TEXT_MIN_CHARS) {
      errors.text = `This is too short to be a job posting (${text.length} of at least ${JOB_TEXT_MIN_CHARS} characters). Paste the full posting: title, tasks and requirements.`;
    } else if (text.length > JOB_TEXT_MAX_CHARS) {
      errors.text = `This is too long (${text.length.toLocaleString("en")} of at most ${JOB_TEXT_MAX_CHARS.toLocaleString("en")} characters). Paste only the posting itself.`;
    }
    if (url) {
      const problem = linkProblem(url);
      if (problem) errors.url = problem;
    }
  } else if (!url) {
    errors.url = "Enter the link to the job posting.";
  } else {
    const problem = linkProblem(url);
    if (problem) errors.url = problem;
  }
  const dateRule = appliedDateField(values.stage);
  const applied = values.appliedAt.trim();
  if (dateRule === "required" && !applied) {
    errors.applied_at = "Enter the date you applied.";
  } else if (dateRule !== "hidden" && applied) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(applied)) errors.applied_at = "Enter a date.";
    else if (applied > todayValue(now)) {
      errors.applied_at = "The date you applied can't be in the future.";
    }
  }
  return errors;
}

/** The request body. In link mode no text is sent, whatever was typed before switching. */
export function addJobRequest(values: AddJobValues): JobCreate {
  const url = values.url.trim();
  const applied = values.appliedAt.trim();
  return {
    text: values.mode === "text" ? values.text.trim() : null,
    url: url || null,
    title: values.title.trim(),
    company: values.company.trim(),
    stage: values.stage,
    applied_at: appliedDateField(values.stage) !== "hidden" && applied ? applied : null,
  };
}

const FIELDS: readonly AddJobField[] = ["text", "url", "title", "company", "stage", "applied_at"];

/**
 * Splits a failed request into messages for inputs and one for the form. The server reports
 * "nothing to add" on `text`; in link mode that input is not on screen, so it moves to `url`.
 */
export function mapAddJobError(
  error: ApiError,
  mode: AddJobMode,
): { fields: AddJobErrors; general: ApiError | null } {
  const fields: AddJobErrors = {};
  for (const field of FIELDS) {
    const message = error.fields[field];
    if (message) fields[field] = message;
  }
  if (mode === "link" && fields.text) {
    fields.url = fields.url ?? fields.text;
    delete fields.text;
  }
  return { fields, general: Object.keys(fields).length > 0 ? null : error };
}
