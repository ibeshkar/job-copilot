// What: builders for interview API objects used by this feature's tests.

import type { RunOut } from "@/lib/api";
import { makeRun } from "@/test/fixtures";

import type { AnswerFeedback, Interview, InterviewQuestion, InterviewTurn } from "./api";

export const JOB_ID = 3;

export function makeQuestion(
  number: number,
  overrides: Partial<InterviewQuestion> = {},
): InterviewQuestion {
  return {
    question: `Question ${number}: tell me about a project you are proud of.`,
    kind: "behavioural",
    requirement_id: "",
    why: "They want to hear what your part was.",
    ...overrides,
  };
}

export function makeFeedback(overrides: Partial<AnswerFeedback> = {}): AnswerFeedback {
  return {
    star_parts: ["situation", "action"],
    relevance: "It answers the question asked.",
    specificity: "It names a tool but no numbers.",
    score: 4,
    improvement: "Say what the result was, with a number.",
    improved_answer: "At DocuMind I built a RAG chatbot and cut answer time by 40%.",
    evidence_ids_used: ["c1"],
    ...overrides,
  };
}

export function makeTurn(number: number, scored = true): InterviewTurn {
  return {
    question: makeQuestion(number),
    answer: `My answer to question ${number}.`,
    feedback: scored ? makeFeedback() : null,
    evidence: [
      {
        chunk_id: "c1",
        doc_name: "synthetic_cv.md",
        snippet: "Built a RAG chatbot.",
        relevance: 0.8,
      },
      { chunk_id: "c2", doc_name: "documind_project.md", snippet: "Not used.", relevance: 0.4 },
    ],
  };
}

export function makeInterview(overrides: Partial<Interview> = {}): Interview {
  return {
    job_id: JOB_ID,
    stage: "not_started",
    message: "",
    turns: [],
    current: null,
    number: 0,
    total: 5,
    answered: 0,
    summary: null,
    overall_score: null,
    ended_early: false,
    past: [],
    latest_run: null,
    ...overrides,
  };
}

/** An interview with `answered` scored answers and question `answered + 1` open. */
export function atQuestion(number: number, overrides: Partial<Interview> = {}): Interview {
  const turns = Array.from({ length: number - 1 }, (_unused, index) => makeTurn(index + 1));
  return makeInterview({
    stage: "question",
    turns,
    current: makeQuestion(number),
    number,
    answered: number - 1,
    ...overrides,
  });
}

export function finishedInterview(overrides: Partial<Interview> = {}): Interview {
  return makeInterview({
    stage: "finished",
    turns: [makeTurn(1), makeTurn(2)],
    answered: 2,
    summary: {
      strongest_areas: ["Python"],
      weakest_areas: ["Quantifying results"],
      next_steps: ["Prepare two stories with numbers"],
    },
    overall_score: 4,
    ended_early: true,
    past: [
      { id: 11, job_id: JOB_ID, created_at: "2026-01-06T10:00:00Z", overall_score: 4, answered: 2 },
    ],
    ...overrides,
  });
}

export function interviewRun(overrides: Partial<RunOut> = {}): RunOut {
  return makeRun({
    id: "run-int-1",
    kind: "interview_answer",
    subject: `job:${JOB_ID}:interview`,
    ...overrides,
  });
}
