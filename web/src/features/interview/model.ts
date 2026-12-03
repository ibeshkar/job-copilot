// What: the interview practice page's state machine and small text helpers, as pure functions.
// Why: which screen is shown follows from two things only: where the server says the
//      interview stands, and whether the user is still reading the feedback for the answer
//      they just gave. Keeping that in one function makes every state testable: not started,
//      question (also when resumed after a reload), feedback, summary, interrupted.
//      The server scores an answer and writes the next question in one step, so "Next
//      question" is a step on this page: it stops showing the feedback.
// Used by: InterviewView and its tests.

import type { Run } from "@/lib/api";

import type { Interview, InterviewQuestion, InterviewSummary, InterviewTurn } from "./api";

export type Screen =
  | { kind: "loading" }
  | { kind: "unavailable"; message: string }
  | { kind: "not_started" }
  | { kind: "question"; number: number; total: number; question: InterviewQuestion }
  | {
      kind: "feedback";
      /** The number of the question that was answered. */
      number: number;
      total: number;
      turn: InterviewTurn;
      /** What "continue" leads to. */
      next: "question" | "summary";
    }
  | { kind: "interrupted"; answered: number; total: number }
  | {
      kind: "summary";
      summary: InterviewSummary | null;
      overallScore: number | null;
      endedEarly: boolean;
      answered: number;
    };

export const UNAVAILABLE_FALLBACK = "Finish the job's fit analysis first.";

/**
 * The screen for an interview.
 *
 * @param interview the server's view (`GET /jobs/{id}/interview`), or undefined while loading
 * @param reviewing the number of the question whose feedback the user is reading, or null
 */
export function screenFor(interview: Interview | undefined, reviewing: number | null): Screen {
  if (interview === undefined) return { kind: "loading" };
  const { stage, total } = interview;
  if (stage === "unavailable") {
    return { kind: "unavailable", message: interview.message || UNAVAILABLE_FALLBACK };
  }
  if (stage === "interrupted") {
    return { kind: "interrupted", answered: interview.answered, total };
  }
  if (reviewing !== null && (stage === "question" || stage === "finished")) {
    const turn = interview.turns[reviewing - 1];
    if (turn?.feedback) {
      return {
        kind: "feedback",
        number: reviewing,
        total,
        turn,
        next: stage === "finished" ? "summary" : "question",
      };
    }
  }
  if (stage === "question" && interview.current) {
    return {
      kind: "question",
      number: interview.number || interview.answered + 1,
      total,
      question: interview.current,
    };
  }
  if (stage === "finished") {
    return {
      kind: "summary",
      summary: interview.summary ?? null,
      overallScore: interview.overall_score ?? null,
      endedEarly: interview.ended_early ?? false,
      answered: interview.answered,
    };
  }
  return { kind: "not_started" };
}

/** The number of the last question that has feedback (0 if none). */
export function lastScoredNumber(interview: Interview | undefined): number {
  const turns = interview?.turns ?? [];
  for (let index = turns.length - 1; index >= 0; index -= 1) {
    if (turns[index]?.feedback) return index + 1;
  }
  return 0;
}

const SCORING_KINDS = new Set(["interview_answer", "interview_retry"]);

/**
 * After a run finished and the interview was read again: the question whose feedback should
 * be shown now, or null. Only a step that scored an answer leads to the feedback screen.
 *
 * @param answeredBefore how many answers had feedback before the run
 */
export function reviewAfterRun(
  run: Pick<Run, "kind" | "status">,
  interview: Interview | undefined,
  answeredBefore: number | null,
): number | null {
  if (run.status !== "succeeded" || !SCORING_KINDS.has(run.kind)) return null;
  const scored = lastScoredNumber(interview);
  if (scored === 0) return null;
  if (answeredBefore !== null && scored <= answeredBefore) return null;
  return scored;
}

export const RUN_TITLES: Record<string, string> = {
  interview_start: "Preparing your first question",
  interview_answer: "Scoring your answer",
  interview_end: "Summarising your interview",
  interview_retry: "Continuing the interview",
};

export const KIND_LABELS: Record<InterviewQuestion["kind"], string> = {
  behavioural: "Behavioural question",
  technical: "Technical question",
  gap: "Question about a gap",
};

export const STAR_PARTS = ["situation", "task", "action", "result"] as const;

/** "4 / 5" for one answer, "4.2 / 5" for an average. */
export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return "No score";
  const text = Number.isInteger(score) ? String(score) : score.toFixed(1);
  return `${text} / 5`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "Date unknown";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Date unknown";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    date,
  );
}

/** A short, stable fingerprint of a text (for the key of a locally kept answer). */
export function textFingerprint(text: string): string {
  let hash = 5381;
  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(index)) >>> 0;
  }
  return hash.toString(36);
}

/**
 * What a typed, unsent answer is stored under: the job, the question's number and the
 * question's own text, so an answer typed for one question is never restored into another.
 */
export function answerDraftResource(jobId: number, number: number): string {
  return `job:${jobId}:interview:q${number}`;
}
