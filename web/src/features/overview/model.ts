// What: the Overview page's pure rules: which feed items go in which section, the first-use
//       steps and their progress, the links of each item, and how times are written.
// Why: kept out of the component so each rule has a unit test (model.test.ts). The upcoming
//      interviews follow the server's count (app/services/overview.py): an open card whose
//      next action is an interview, or which is in the Interview stage, due from today to
//      seven days ahead.
// Used by: OverviewView.tsx.

import type { BoardStage } from "@/theme";

import type { ActivityItem } from "./api";

export const INTERVIEW_DAYS = 7;

function startOfDay(date: Date): Date {
  const day = new Date(date);
  day.setHours(0, 0, 0, 0);
  return day;
}

export function isInterviewAction(item: ActivityItem): boolean {
  return (
    item.kind === "next_action" &&
    item.job?.status !== "rejected" &&
    (item.job?.status === "interview" || /interview/i.test(item.title))
  );
}

/** Interviews from the start of today to seven days ahead, soonest first. */
export function upcomingInterviews(items: readonly ActivityItem[], now: Date): ActivityItem[] {
  const start = startOfDay(now).getTime();
  const end = now.getTime() + INTERVIEW_DAYS * 24 * 60 * 60 * 1000;
  return items
    .filter((item) => {
      const at = new Date(item.at).getTime();
      return isInterviewAction(item) && at >= start && at <= end;
    })
    .sort((a, b) => a.at.localeCompare(b.at));
}

/** Every next action that is not an upcoming interview, soonest (or most overdue) first. */
export function nextActions(items: readonly ActivityItem[], now: Date): ActivityItem[] {
  const interviews = new Set(upcomingInterviews(items, now).map((item) => item.id));
  return items
    .filter((item) => item.kind === "next_action" && !interviews.has(item.id))
    .sort((a, b) => a.at.localeCompare(b.at));
}

/** Things only the user can settle: Gmail reviews, applications at a review, failed runs. */
export function needsAttention(items: readonly ActivityItem[]): ActivityItem[] {
  return items.filter(
    (item) =>
      item.kind === "gmail_review" || item.kind === "approval" || item.kind === "run_failed",
  );
}

/** Card moves, newest first, at most `limit`. */
export function recentChanges(items: readonly ActivityItem[], limit = 8): ActivityItem[] {
  return items.filter((item) => item.kind === "stage_move").slice(0, limit);
}

export function isOverdue(item: ActivityItem, now: Date): boolean {
  return new Date(item.at).getTime() < startOfDay(now).getTime();
}

/** Where an item leads. */
export function itemHref(item: ActivityItem): string {
  switch (item.kind) {
    case "gmail_review":
      return item.evidence_id
        ? `/gmail?tab=review&update=message-${item.evidence_id}`
        : "/gmail?tab=review";
    case "run_failed":
      if (item.job) return `/board/${item.job.id}`;
      if (item.run_kind?.startsWith("gmail")) return "/gmail";
      if (item.run_kind?.includes("documents")) return "/memory#documents";
      return "/overview";
    default:
      return item.job ? `/board/${item.job.id}` : "/board";
  }
}

const REVIEW_STEPS: Record<string, string> = {
  fit_review: "Review the fit check",
  claim_check: "Check the claims about you",
  draft_review: "Review the draft",
};

/** The line under an application that waits at a review step. */
export function approvalLine(item: ActivityItem): string {
  return REVIEW_STEPS[item.detail] ?? "Waiting for your decision";
}

/**
 * A "Needs your attention" line: who it is about, then what is waiting. The company is plain
 * text from a posting or a message header (render it as text); without one the line stands
 * alone. Example: { company: "Nordlicht Robotics", text: "an email needs your decision" }.
 */
export function attentionLine(item: ActivityItem): { company: string | null; text: string } {
  const what =
    item.kind === "gmail_review"
      ? "An email needs your decision"
      : item.kind === "approval"
        ? approvalLine(item)
        : `${item.title} did not finish`;
  const company = (item.job?.company || item.company || "").trim() || null;
  return { company, text: company ? what.charAt(0).toLowerCase() + what.slice(1) : what };
}

export const SOURCE_LABELS: Record<string, string> = {
  manual: "You moved it",
  copilot: "Moved in Copilot Chat",
  workflow: "Moved by the application steps",
  gmail: "From an email",
  discovery: "From Find jobs",
};

export function stageOf(value: string | null | undefined): BoardStage {
  return value === "applied" || value === "interview" || value === "offer" || value === "rejected"
    ? value
    : "saved";
}

// ---------------------------------------------------------------- first use

export interface SetupStep {
  id: "cv" | "job" | "gmail";
  label: string;
  description: string;
  href: string;
  action: string;
  done: boolean;
}

export function setupSteps(state: {
  hasDocuments: boolean;
  jobCount: number;
  gmailConnected: boolean;
}): SetupStep[] {
  return [
    {
      id: "cv",
      label: "Add your CV",
      description: "Fit checks and drafts only use what your own documents say.",
      href: "/memory#documents",
      action: "Add documents",
      done: state.hasDocuments,
    },
    {
      id: "job",
      label: "Find or add a job",
      description: "Search the job sources, or paste a posting you found yourself.",
      href: "/jobs",
      action: "Find jobs",
      done: state.jobCount > 0,
    },
    {
      id: "gmail",
      label: "Connect Gmail",
      description: "Application emails then move your cards; email text is never kept.",
      href: "/gmail",
      action: "Connect Gmail",
      done: state.gmailConnected,
    },
  ];
}

// ---------------------------------------------------------------- time

const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
const DAY = new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric" });

/** "Today, 10:00", "Tomorrow", "Tue, Dec 16, 10:00" (viewer's zone). */
export function dueText(iso: string, timed: boolean, now: Date): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const days = Math.round((startOfDay(date).getTime() - startOfDay(now).getTime()) / 86_400_000);
  const day =
    days === 0 ? "Today" : days === 1 ? "Tomorrow" : days === -1 ? "Yesterday" : DAY.format(date);
  return timed ? `${day}, ${TIME.format(date)}` : day;
}

/** "just now", "5 min ago", "3 h ago", "Yesterday", "Dec 12". */
export function agoText(iso: string, now: Date): string {
  const date = new Date(iso);
  const seconds = Math.round((now.getTime() - date.getTime()) / 1000);
  if (Number.isNaN(seconds)) return "";
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (startOfDay(date).getTime() === startOfDay(now).getTime()) {
    return `${Math.floor(seconds / 3600)} h ago`;
  }
  return dueText(iso, false, now);
}
