// What: the Interview prep list's rows: each application in the Interview stage joined with
//       where its practice interview stands, plus the other jobs that already have practice.
// Why: kept pure so the join and the order have a unit test (prep.test.ts). The interview date
//      is the card's next action when that action is planned (a time, or a day).
// Used by: InterviewPrepView.tsx.

import type { Board } from "@/features/board/api";

import type { InterviewOverview } from "./api";

type Card = Board["columns"][number]["cards"][number];

export interface PrepRow {
  jobId: number;
  title: string;
  company: string;
  companyDomain: string | null;
  /** The planned interview (the card's next action), ISO, or null. */
  interviewAt: string | null;
  /** True when `interviewAt` carries a time of day. */
  timed: boolean;
  nextAction: string | null;
  practice: InterviewOverview | null;
}

function interviewMoment(card: Card): { at: string | null; timed: boolean } {
  if (card.next_action_at) return { at: card.next_action_at, timed: true };
  if (card.next_action_date) return { at: `${card.next_action_date}T00:00:00`, timed: false };
  return { at: null, timed: false };
}

/** Interview-stage applications: those with a planned date first (soonest first), then the
 *  others in board order. */
export function prepRows(board: Board, practice: readonly InterviewOverview[]): PrepRow[] {
  const byJob = new Map(practice.map((row) => [row.job_id, row]));
  const cards = board.columns.find((column) => column.status === "interview")?.cards ?? [];
  const rows = cards.map((card): PrepRow => {
    const { at, timed } = interviewMoment(card);
    return {
      jobId: card.id,
      title: card.title,
      company: card.company,
      companyDomain: card.company_domain ?? null,
      interviewAt: at,
      timed,
      nextAction: card.next_action ?? null,
      practice: byJob.get(card.id) ?? null,
    };
  });
  const dated = rows
    .filter((row) => row.interviewAt)
    .sort((a, b) => a.interviewAt!.localeCompare(b.interviewAt!));
  return [...dated, ...rows.filter((row) => !row.interviewAt)];
}

/** Jobs outside the Interview stage that already have practice (open or finished). */
export function otherPractice(
  board: Board,
  practice: readonly InterviewOverview[],
): InterviewOverview[] {
  const interviewIds = new Set(
    (board.columns.find((column) => column.status === "interview")?.cards ?? []).map((c) => c.id),
  );
  return practice.filter(
    (row) => !interviewIds.has(row.job_id) && (row.can_resume || row.finished_count > 0),
  );
}

/** "Continue" for an open interview, "Start practice" otherwise. */
export function practiceAction(row: InterviewOverview | null): "Continue" | "Start practice" {
  return row?.can_resume ? "Continue" : "Start practice";
}
