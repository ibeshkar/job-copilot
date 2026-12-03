// What: the wording and small rules of "What I know about you" without React: where a writing
//       rule came from, whether it can be undone, how usage numbers read, what "Delete all my
//       data" removes, and the periods of the usage summary.
// Why: these are the statements users rely on when they decide what to keep; as pure
//      functions they are tested without rendering.
// Used by: MemoryView.tsx, RuleList.tsx, UsagePanel.tsx, DeleteAllData.tsx.

import type { ApiError } from "@/lib/api";

import type { StyleRule } from "./api";

/** The word the server requires for "Delete all my data" (app/api/routers/insights.py). */
export const DELETE_CONFIRM_WORD = "DELETE";

/** app/config.py: FACT_*_CHARS, STYLE_RULE_*_CHARS. */
export const FACT_LIMITS = { min: 5, max: 500 } as const;
export const RULE_LIMITS = { min: 5, max: 300 } as const;

/** Exactly what the server removes (docstring of POST /insights/delete-all). */
export const DELETED_WITH_ALL_DATA: readonly string[] = [
  "Your profile and writing preferences",
  "Confirmed facts and writing rules",
  "Your CV and every other document, with their search index",
  "All jobs on the board with their fit analyses, drafts, approvals, notes and history",
  "Copilot chats and interview practice",
  "Usage records and the log of background runs",
  "Gmail tracking data, ATS CV reviews and saved job searches and listings",
];

export const KEPT_WITH_ALL_DATA =
  "Your account stays: you remain signed in and can set everything up again.";

const SOURCE_LABELS: Record<StyleRule["source"], string> = {
  edit_diff: "Learned from an edit you made to a draft",
  rating: "Learned from your ratings",
  explicit: "Added by you",
};

export function ruleSourceLabel(source: StyleRule["source"]): string {
  return SOURCE_LABELS[source] ?? "Writing rule";
}

/** Learned rules can be undone (the app forgets them); rules the user typed are deleted. */
export function isLearnedRule(rule: Pick<StyleRule, "source">): boolean {
  return rule.source === "edit_diff" || rule.source === "rating";
}

/** Checks a fact or rule text in the browser. Returns the message, or null when it is fine. */
export function textProblem(
  text: string,
  limits: { min: number; max: number },
  noun: string,
): string | null {
  const length = text.trim().length;
  if (length === 0) return `Enter the ${noun}.`;
  if (length < limits.min) return `The ${noun} is too short (at least ${limits.min} characters).`;
  if (length > limits.max) return `The ${noun} is too long (at most ${limits.max} characters).`;
  return null;
}

/**
 * The message to show under a text input after the server refused it. The server names the
 * stored field ("rule", "fact"), not the request's "text", so any field message is taken.
 */
export function textErrorMessage(error: ApiError | null): string | null {
  if (error === null) return null;
  const first = Object.values(error.fields)[0];
  return first ?? error.message;
}

export function formatTokens(count: number): string {
  return count.toLocaleString("en");
}

/** Costs are estimates in US dollars; small amounts keep four decimals. */
export function formatCost(usd: number): string {
  const digits = usd !== 0 && Math.abs(usd) < 1 ? 4 : 2;
  return `$${usd.toFixed(digits)}`;
}

export function formatLatency(milliseconds: number | null | undefined): string {
  if (milliseconds === null || milliseconds === undefined) return "–";
  return milliseconds >= 1000
    ? `${(milliseconds / 1000).toFixed(1)} s`
    : `${Math.round(milliseconds)} ms`;
}

/** "analyse_fit" → "Analyse fit" */
export function actionLabel(action: string): string {
  const words = action.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Unknown";
}

export const USAGE_PERIODS = [
  { value: "all", label: "All time", days: null },
  { value: "today", label: "Today", days: 0 },
  { value: "7", label: "Last 7 days", days: 7 },
  { value: "30", label: "Last 30 days", days: 30 },
] as const;

export type UsagePeriod = (typeof USAGE_PERIODS)[number]["value"];

/** The `since` parameter for a period: null for all time, else an ISO timestamp. */
export function periodSince(period: UsagePeriod, now: Date = new Date()): string | null {
  const choice = USAGE_PERIODS.find((item) => item.value === period);
  if (!choice || choice.days === null) return null;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - choice.days);
  return start.toISOString();
}
