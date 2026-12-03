// What: turns the kept messages (GET /gmail/evidence) into the "What happened" timeline and
//       decides what the Undo control of each entry shows.
// Why: the timeline answers "why did this card move?" — card, previous stage, new stage, the
//      email's date, the source email and the reason — and "can I take it back?".
// Used by: MoveTimeline.tsx.

import { cardName } from "./format";
import type { GmailEvidence, GmailMove, JobCard } from "./types";

export type UndoState =
  /** The move can be undone now. */
  | "available"
  /** It was undone already. */
  | "undone"
  /** It is not the card's most recent move any more (a later email or the user moved it). */
  | "superseded";

export function undoState(move: Pick<GmailMove, "undone" | "can_undo">): UndoState {
  if (move.undone) return "undone";
  return move.can_undo ? "available" : "superseded";
}

export const UNDO_SUPERSEDED_TEXT =
  "Can't be undone from here: only a card's most recent move can be undone, and this card has changed since (a later email, or a change you made yourself).";

export interface TimelineEntry {
  /** The evidence row id: stable key. */
  id: number;
  evidence: GmailEvidence;
  jobId: number | null;
  /** The card's name as the board shows it; from the email's employer and role if the card is gone. */
  cardTitle: string;
  /** False when the card no longer exists on the board. */
  cardExists: boolean;
  /** The move the message caused, or null when it was only linked. */
  move: GmailMove | null;
  undo: UndoState | null;
}

/**
 * The messages that were applied to a card, newest email first: those that moved it and
 * those that were linked without a move (with the reason the card stayed where it was).
 * Messages still waiting in the review queue, or dismissed, are not part of the timeline.
 */
export function buildTimeline(
  items: readonly GmailEvidence[],
  cards: ReadonlyMap<number, Pick<JobCard, "title" | "company">> = new Map(),
): TimelineEntry[] {
  return items
    .filter((item) => item.outcome === "moved" || item.outcome === "linked" || item.move)
    .map((item): TimelineEntry => {
      const jobId = item.job_id ?? null;
      const card = jobId !== null ? cards.get(jobId) : undefined;
      const fromMail = cardName(item.role, item.employer);
      const move = item.move ?? null;
      return {
        id: item.id,
        evidence: item,
        jobId,
        cardTitle: card ? cardName(card.title, card.company) : fromMail || "A card",
        cardExists: card !== undefined,
        move,
        undo: move ? undoState(move) : null,
      };
    })
    .sort((a, b) => entryTime(b) - entryTime(a));
}

function entryTime(entry: TimelineEntry): number {
  const time = new Date(entry.move?.evidence_at ?? entry.evidence.date).getTime();
  return Number.isNaN(time) ? 0 : time;
}

/** How many entries actually moved a card (and are still in effect). */
export function activeMoveCount(entries: readonly TimelineEntry[]): number {
  return entries.filter((entry) => entry.move !== null && !entry.move.undone).length;
}

/** Looks cards up by id from the board's columns. */
export function cardsById(
  columns: readonly { cards: readonly JobCard[] }[] | undefined,
): Map<number, JobCard> {
  const map = new Map<number, JobCard>();
  for (const column of columns ?? []) for (const card of column.cards) map.set(card.id, card);
  return map;
}
