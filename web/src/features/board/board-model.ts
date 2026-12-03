// What: the board's logic without React: columns in a fixed order, search and filter, the
//       labels on a card (fit, due date, where a move came from), and what a move changes.
// Why: these rules decide what the user reads on every card; as pure functions they are
//      tested without rendering anything.
// Used by: BoardView.tsx, JobCardItem.tsx, JobDrawer.tsx.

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
  const haystack = [card.title, card.company, card.notes, card.next_action ?? ""]
    .join("\n")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}

/** The five columns in board order, each with the cards that pass the filters. */
export function groupBoard(
  board: Board | undefined,
  filters: BoardFilters = NO_FILTERS,
): StageColumn[] {
  const cards = (board?.columns ?? []).flatMap((column: BoardColumn) => column.cards);
  return BOARD_STAGES.map((stage) => {
    const inStage = cards.filter((card) => stageOf(card) === stage);
    return {
      stage,
      label: boardStageStyles[stage].label,
      cards: inStage.filter((card) => matchesFilters(card, filters)),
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
  copilot: "Copilot chat (approved by you)",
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
