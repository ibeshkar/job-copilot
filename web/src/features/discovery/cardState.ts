// What: what a listing's card may say about the board and about applying, derived from the
//       API's record of what the user did (`ListingOut.actions`).
// Why: the rule of this feature is that opening a link never means "applied". Only the board
//      card's own column says so, and the only control here that moves it is the explicit
//      confirmation. Keeping the rule in one pure function makes it testable.
// Used by: ListingCard.tsx, ResultCard.tsx.

import { isBoardStage, type BoardStage } from "@/theme/status";

import type { Listing } from "./types";

export type ApplyStep =
  /** Nothing happened yet. */
  | "not_started"
  /** The application link was opened. This is NOT an application. */
  | "link_opened"
  /** The board card is in Applied or a later column. */
  | "applied";

export interface CardState {
  /** The listing has a card on the board. */
  onBoard: boolean;
  /** The card's column, when it is one this app knows. */
  stage: BoardStage | null;
  jobId: number | null;
  applyStep: ApplyStep;
  /** The posting has a validated link the browser may open. */
  canOpenOriginal: boolean;
  /** There is a validated link to apply through (a separate one, or the posting page). */
  canOpenApplyLink: boolean;
  /** "I submitted my application" is offered until the card is past Saved. */
  canConfirmApplied: boolean;
}

const PAST_SAVED: readonly BoardStage[] = ["applied", "interview", "offer", "rejected"];

export function deriveCardState(
  listing: Pick<Listing, "actions" | "original_url" | "apply_url" | "link_status">,
): CardState {
  const { actions } = listing;
  const status = actions.board_status ?? null;
  const stage = status !== null && isBoardStage(status) ? status : null;
  const onBoard = status !== null;

  let applyStep: ApplyStep = "not_started";
  // Only the board decides "applied". `apply_link_opened_at` alone never does, and neither
  // does an earlier confirmation whose card was moved back or removed since.
  if (stage !== null && PAST_SAVED.includes(stage)) applyStep = "applied";
  else if (actions.apply_link_opened_at) applyStep = "link_opened";

  const hasOriginal = listing.link_status === "ok" && Boolean(listing.original_url);
  return {
    onBoard,
    stage,
    jobId: onBoard ? (actions.saved_job_id ?? null) : null,
    applyStep,
    canOpenOriginal: hasOriginal,
    canOpenApplyLink: Boolean(listing.apply_url) || hasOriginal,
    canConfirmApplied: applyStep !== "applied",
  };
}

/** CV Studio → Tailor to job, with this saved role chosen. */
export function cvTailorHref(listingId: number, jobId: number): string {
  const query = new URLSearchParams({
    tab: "tailor",
    listing: String(listingId),
    job: String(jobId),
  });
  return `/cv?${query.toString()}`;
}

/** The ATS CV review page for a listing. That page reads `listing` (and `job` once saved). */
export function cvReviewHref(listingId: number, jobId: number | null): string {
  const query = new URLSearchParams({ listing: String(listingId) });
  if (jobId !== null) query.set("job", String(jobId));
  return `/cv?${query.toString()}`;
}
