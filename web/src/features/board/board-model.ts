// What: the board's logic without React: columns in a fixed order, search and filter, the
//       labels on a card (fit, due date, where a move came from), and what a move changes.
// Why: these rules decide what the user reads on every card; as pure functions they are
//      tested without rendering anything.
// Used by: BoardView.tsx, BoardColumns.tsx, BoardTable.tsx, JobCardItem.tsx, JobDrawer.tsx.

import {
  BOARD_STAGES,
  boardStageStyles,
  isBoardStage,
  type BoardStage,
  type ToneName,
} from "@/theme";

import type { Board, BoardColumn, BoardEvent, JobCard, Transition } from "./api";

export interface StageColumn {
  stage: BoardStage;
  label: string;
  cards: JobCard[];
  /** Cards in this stage before search and filter. */
  total: number;
}

export interface BoardFilters {
  /** Free text: matches role, employer, notes and next action. */
  query: string;
  /** Only cards whose workflow waits for a decision of the user. */
  waitingOnly: boolean;
}

export const NO_FILTERS: BoardFilters = { query: "", waitingOnly: false };

export function stageLabel(stage: string): string {
  return isBoardStage(stage) ? boardStageStyles[stage].label : stage;
}

/** The card's column. A status this client does not know is shown under Saved, never lost. */
export function stageOf(card: Pick<JobCard, "status">): BoardStage {
  return isBoardStage(card.status) ? card.status : "saved";
}

export function hasFilters(filters: BoardFilters): boolean {
  return filters.query.trim() !== "" || filters.waitingOnly;
}

export function matchesFilters(card: JobCard, filters: BoardFilters): boolean {
  if (filters.waitingOnly && !card.waiting_for_you) return false;
  const words = filters.query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const haystack = [
    card.title,
    card.company,
    card.notes,
    card.next_action ?? "",
    card.location ?? "",
  ]
    .join("\n")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}

/** The five columns in board order, each with the cards that pass the filters, sorted. */
export function groupBoard(
  board: Board | undefined,
  filters: BoardFilters = NO_FILTERS,
  sort: BoardSort | null = null,
): StageColumn[] {
  const cards = (board?.columns ?? []).flatMap((column: BoardColumn) => column.cards);
  return BOARD_STAGES.map((stage) => {
    const inStage = cards.filter((card) => stageOf(card) === stage);
    const shown = inStage.filter((card) => matchesFilters(card, filters));
    return {
      stage,
      label: boardStageStyles[stage].label,
      cards: sort ? sortCards(shown, sort) : shown,
      total: inStage.length,
    };
  });
}

export function countShown(columns: readonly StageColumn[]): number {
  return columns.reduce((sum, column) => sum + column.cards.length, 0);
}

/** The employer line: the posting may not have named one yet. */
export function employerLabel(card: Pick<JobCard, "company" | "company_known">): string {
  return card.company_known ? card.company : "Employer not known yet";
}

const FIT_WORDS: Record<NonNullable<JobCard["fit_band"]>, string> = {
  strong: "strong",
  partial: "partial",
  weak: "weak",
};

const FIT_TONES: Record<NonNullable<JobCard["fit_band"]>, ToneName> = {
  strong: "green",
  partial: "amber",
  weak: "red",
};

/** "Fit 84 · strong", or null while the job has no fit score. */
export function fitLabel(card: Pick<JobCard, "fit_score" | "fit_band">): string | null {
  if (card.fit_score === null || card.fit_score === undefined) return null;
  return card.fit_band
    ? `Fit ${card.fit_score} · ${FIT_WORDS[card.fit_band]}`
    : `Fit ${card.fit_score}`;
}

export function fitTone(card: Pick<JobCard, "fit_band">): ToneName {
  return card.fit_band ? FIT_TONES[card.fit_band] : "neutral";
}

const SOURCE_LABELS: Record<string, string> = {
  manual: "You",
  copilot: "Copilot Chat (approved by you)",
  workflow: "Application workflow",
  discovery: "Job search",
  gmail: "Gmail tracking",
};

/** Who or what moved a card, for the history. */
export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? source;
}

/** Short hints on a card about where it, or its current stage, came from. */
export function originHints(card: Pick<JobCard, "listing_id" | "status_source">): string[] {
  const hints: string[] = [];
  if (card.listing_id !== null && card.listing_id !== undefined) hints.push("From job search");
  switch (card.status_source) {
    case "gmail":
      hints.push("Moved by Gmail tracking");
      break;
    case "copilot":
      hints.push("Moved by copilot chat");
      break;
    case "workflow":
      hints.push("Moved by the workflow");
      break;
    case "discovery":
      hints.push("Marked as applied in job search");
      break;
    default:
      break;
  }
  return hints;
}

/** Parses "2026-12-24" as a local calendar day (not as UTC midnight). */
export function parseDay(value: string | null | undefined): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  if (!match) return null;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDay(value: string | null | undefined): string {
  const date = parseDay(value);
  if (!date) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export interface NextAction {
  /** "Call the recruiter · due 12 Dec 2026" */
  text: string;
  overdue: boolean;
}

/** The card's next step with its due date; null when neither is set. */
export function nextAction(
  card: Pick<JobCard, "next_action" | "next_action_date">,
  today: Date = new Date(),
): NextAction | null {
  const action = card.next_action?.trim() ?? "";
  const due = parseDay(card.next_action_date);
  if (!action && !due) return null;
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const overdue = due !== null && due.getTime() < startOfToday.getTime();
  const dueText = due ? `${overdue ? "was due" : "due"} ${formatDay(card.next_action_date)}` : "";
  return { text: [action || "Next step", dueText].filter(Boolean).join(" · "), overdue };
}

/** The stages a card can be moved to: every one but its own. */
export function moveTargets(card: Pick<JobCard, "status">): BoardStage[] {
  const current = stageOf(card);
  return BOARD_STAGES.filter((stage) => stage !== current);
}

/** The board after a move the server confirmed (shown at once; the board is then re-read). */
export function applyTransition(board: Board, transition: Transition): Board {
  if (!transition.applied) return board;
  const moved = board.columns
    .flatMap((column) => column.cards)
    .find((card) => card.id === transition.job_id);
  if (!moved) return board;
  const next: JobCard = { ...moved, status: transition.to_status };
  return {
    ...board,
    columns: board.columns.map((column) => {
      const without = column.cards.filter((card) => card.id !== transition.job_id);
      return {
        ...column,
        cards: column.status === transition.to_status ? [next, ...without] : without,
      };
    }),
  };
}

/** "Saved → Applied" */
export function describeMove(event: Pick<BoardEvent, "from_status" | "to_status">): string {
  return `${stageLabel(event.from_status)} → ${stageLabel(event.to_status)}`;
}

/** What the page tells the user after a move, an undo, or a move the server did not apply. */
export type MoveNotice =
  | {
      kind: "moved";
      jobId: number;
      title: string;
      from: string;
      to: string;
      eventId: number | null;
    }
  | { kind: "undone"; jobId: number; title: string; to: string }
  | { kind: "skipped"; jobId: number; title: string; reason: string };

export function noticeFor(title: string, transition: Transition, undo = false): MoveNotice {
  if (!transition.applied) {
    return {
      kind: "skipped",
      jobId: transition.job_id,
      title,
      reason: transition.reason || "The card was not moved.",
    };
  }
  if (undo) return { kind: "undone", jobId: transition.job_id, title, to: transition.to_status };
  return {
    kind: "moved",
    jobId: transition.job_id,
    title,
    from: transition.from_status,
    to: transition.to_status,
    eventId: transition.event_id ?? null,
  };
}

export function noticeText(notice: MoveNotice): string {
  switch (notice.kind) {
    case "moved":
      return `Moved “${notice.title}” from ${stageLabel(notice.from)} to ${stageLabel(notice.to)}.`;
    case "undone":
      return `Move undone. “${notice.title}” is back in ${stageLabel(notice.to)}.`;
    case "skipped":
      return `“${notice.title}” was not moved. ${notice.reason}`;
  }
}

// ---------------------------------------------------------------- card anatomy (redesign P2)

/** The four main columns. Rejected is the collapsible Closed column after them. */
export const MAIN_STAGES = ["saved", "applied", "interview", "offer"] as const;
export type MainStage = (typeof MAIN_STAGES)[number];

const WORK_MODE_LABELS: Record<JobCard["work_mode"], string | null> = {
  onsite: "On-site",
  hybrid: "Hybrid",
  remote: "Remote",
  unknown: null,
};

/** "Berlin · Hybrid", "Remote", "Berlin"; null when neither the place nor the mode is known. */
export function whereLabel(card: Pick<JobCard, "location" | "work_mode">): string | null {
  const parts = [card.location?.trim() || null, WORK_MODE_LABELS[card.work_mode]];
  const known = parts.filter((part): part is string => Boolean(part));
  return known.length > 0 ? known.join(" · ") : null;
}

function validDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * When the card entered its current stage: the day the user applied for Applied, otherwise the
 * last stage change, otherwise the day it was added. The board's "stage date" sort uses it.
 */
export function stageDate(
  card: Pick<JobCard, "status" | "applied_at" | "status_changed_at" | "created_at">,
): Date | null {
  if (stageOf(card) === "applied") {
    const applied = validDate(card.applied_at);
    if (applied) return applied;
  }
  return validDate(card.status_changed_at) ?? validDate(card.created_at);
}

/** "Dec 12" in this year, "Dec 12, 2025" otherwise; in the given time zone (default: the user's). */
export function formatShortDate(date: Date, now: Date = new Date(), timeZone?: string): string {
  const year = (value: Date) =>
    new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone }).format(value);
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    ...(year(date) === year(now) ? {} : { year: "numeric" }),
    timeZone,
  });
}

/** "14:30": 24-hour clock in the given time zone (default: the user's). */
export function formatTime(date: Date, timeZone?: string): string {
  return date.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone,
  });
}

const DATE_LINE_PREFIX: Record<BoardStage, string> = {
  saved: "Saved",
  applied: "Applied",
  interview: "Since",
  offer: "Offer since",
  rejected: "Closed",
};

/** The card's date line: "Saved Dec 12", "Applied Dec 9", "Closed Dec 3"; null without a date. */
export function dateLine(
  card: Pick<JobCard, "status" | "applied_at" | "status_changed_at" | "created_at">,
  now: Date = new Date(),
  timeZone?: string,
): string | null {
  const date = stageDate(card);
  if (!date) return null;
  return `${DATE_LINE_PREFIX[stageOf(card)]} ${formatShortDate(date, now, timeZone)}`;
}

export interface DueLine {
  /** "Dec 16 · 10:00", or "Dec 16" when only a day was set. */
  when: string;
  /** The machine-readable value for <time dateTime>. */
  dateTime: string;
  /** The next action's own words, e.g. "Technical interview (video call)". */
  action: string | null;
  overdue: boolean;
}

/** The card's next step with its due date (and time, when one was set); null without a date. */
export function dueLine(
  card: Pick<JobCard, "next_action" | "next_action_date" | "next_action_at">,
  now: Date = new Date(),
  timeZone?: string,
): DueLine | null {
  const action = card.next_action?.trim() || null;
  const at = validDate(card.next_action_at);
  if (at) {
    return {
      when: `${formatShortDate(at, now, timeZone)} · ${formatTime(at, timeZone)}`,
      dateTime: card.next_action_at as string,
      action,
      overdue: at.getTime() < now.getTime(),
    };
  }
  const day = parseDay(card.next_action_date);
  if (!day) return null;
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return {
    when: formatShortDate(day, now),
    dateTime: card.next_action_date as string,
    action,
    overdue: day.getTime() < startOfToday.getTime(),
  };
}

// ---------------------------------------------------------------- sort

export type SortKey = "stage_date" | "company" | "created" | "role" | "stage" | "location" | "next";
export type SortDirection = "asc" | "desc";

export interface BoardSort {
  key: SortKey;
  direction: SortDirection;
}

/** Newest stage change first: the order of the mockup's columns. */
export const DEFAULT_SORT: BoardSort = { key: "stage_date", direction: "desc" };

/** The Sort menu's choices (the list's column headers offer the rest). */
export const SORT_CHOICES: readonly { key: SortKey; label: string; direction: SortDirection }[] = [
  { key: "stage_date", label: "Stage date (newest first)", direction: "desc" },
  { key: "company", label: "Company (A to Z)", direction: "asc" },
  { key: "created", label: "Date added (newest first)", direction: "desc" },
];

/** The direction a column starts with when its header is chosen: dates newest first. */
export function firstDirection(key: SortKey): SortDirection {
  return key === "stage_date" || key === "created" ? "desc" : "asc";
}

const collator = new Intl.Collator("en", { sensitivity: "base", numeric: true });

function time(date: Date | null): number | null {
  return date ? date.getTime() : null;
}

function nextTime(card: JobCard): number | null {
  return time(validDate(card.next_action_at)) ?? time(parseDay(card.next_action_date));
}

type SortValue = string | number | null;

function sortValue(card: JobCard, key: SortKey): SortValue {
  switch (key) {
    case "stage_date":
      return time(stageDate(card));
    case "created":
      return time(validDate(card.created_at));
    case "company":
      return card.company_known ? card.company : null;
    case "role":
      return card.title;
    case "stage":
      return BOARD_STAGES.indexOf(stageOf(card));
    case "location":
      return whereLabel(card);
    case "next":
      return nextTime(card);
  }
}

function compareValues(a: SortValue, b: SortValue): number {
  if (typeof a === "string" && typeof b === "string") return collator.compare(a, b);
  return (a as number) - (b as number);
}

/**
 * The cards in the chosen order. Cards without a value (no date, no location, employer not
 * known) always come last, whatever the direction; ties keep the newest stage change first.
 */
export function sortCards(cards: readonly JobCard[], sort: BoardSort): JobCard[] {
  const sign = sort.direction === "asc" ? 1 : -1;
  const byStageDate = (a: JobCard, b: JobCard): number =>
    (time(stageDate(b)) ?? 0) - (time(stageDate(a)) ?? 0) || b.id - a.id;
  return [...cards].sort((a, b) => {
    const left = sortValue(a, sort.key);
    const right = sortValue(b, sort.key);
    if (left === null || right === null) {
      if (left !== right) return left === null ? 1 : -1;
      return byStageDate(a, b);
    }
    return sign * compareValues(left, right) || byStageDate(a, b);
  });
}

// ---------------------------------------------------------------- views and preferences

export type BoardViewMode = "board" | "list";

export function viewFromParam(value: string | null): BoardViewMode {
  return value === "list" ? "list" : "board";
}

/** Where the open/closed state of the Closed column is kept (per user, this browser only). */
export function closedColumnKey(userId: number): string {
  return `jc:board:u${userId}:closed-open`;
}
