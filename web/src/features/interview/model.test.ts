import { describe, expect, it } from "vitest";

import { toRun } from "@/lib/api";

import {
  answerDraftResource,
  formatScore,
  lastScoredNumber,
  reviewAfterRun,
  screenFor,
  textFingerprint,
} from "./model";
import { atQuestion, finishedInterview, interviewRun, makeInterview, makeTurn } from "./testing";

describe("screenFor: the interview state machine", () => {
  it("loading until the server answered", () => {
    expect(screenFor(undefined, null)).toEqual({ kind: "loading" });
  });

  it("unavailable until the fit analysis is done, with the server's message", () => {
    const view = makeInterview({ stage: "unavailable", message: "Run the fit analysis first." });
    expect(screenFor(view, null)).toEqual({
      kind: "unavailable",
      message: "Run the fit analysis first.",
    });
  });

  it("not started", () => {
    expect(screenFor(makeInterview(), null)).toEqual({ kind: "not_started" });
  });

  it("question: the open question with its number of the total", () => {
    const screen = screenFor(atQuestion(1), null);
    expect(screen).toMatchObject({ kind: "question", number: 1, total: 5 });
  });

  it("resumed: after a reload the open question is shown, not old feedback", () => {
    // Two answers are scored, question 3 is open, and nothing is being reviewed.
    const screen = screenFor(atQuestion(3), null);
    expect(screen).toMatchObject({ kind: "question", number: 3 });
    if (screen.kind === "question") expect(screen.question.question).toMatch(/^Question 3/);
  });

  it("feedback: the answer just scored, with the next question waiting", () => {
    const screen = screenFor(atQuestion(2), 1);
    expect(screen).toMatchObject({ kind: "feedback", number: 1, next: "question" });
    if (screen.kind === "feedback") expect(screen.turn.feedback?.score).toBe(4);
  });

  it("feedback on the last answer leads to the summary", () => {
    expect(screenFor(finishedInterview({ ended_early: false }), 2)).toMatchObject({
      kind: "feedback",
      number: 2,
      next: "summary",
    });
  });

  it("falls back to the question when the reviewed answer has no feedback", () => {
    const view = atQuestion(2, { turns: [makeTurn(1, false)] });
    expect(screenFor(view, 1)).toMatchObject({ kind: "question", number: 2 });
    expect(screenFor(atQuestion(2), 7)).toMatchObject({ kind: "question", number: 2 });
  });

  it("summary when finished, also when ended before any answer", () => {
    expect(screenFor(finishedInterview(), null)).toMatchObject({
      kind: "summary",
      overallScore: 4,
      endedEarly: true,
      answered: 2,
    });
    const empty = makeInterview({ stage: "finished", ended_early: true });
    expect(screenFor(empty, null)).toMatchObject({ kind: "summary", summary: null });
  });

  it("failed: an interrupted step wins over feedback and keeps the count of answers", () => {
    const view = makeInterview({
      stage: "interrupted",
      turns: [makeTurn(1), makeTurn(2, false)],
      answered: 1,
    });
    expect(screenFor(view, null)).toEqual({ kind: "interrupted", answered: 1, total: 5 });
    expect(screenFor(view, 1)).toMatchObject({ kind: "interrupted" });
  });
});

describe("reviewAfterRun", () => {
  const answered = toRun(interviewRun({ status: "succeeded" }));

  it("shows the feedback of the answer a finished scoring step added", () => {
    expect(reviewAfterRun(answered, atQuestion(2), 0)).toBe(1);
    expect(reviewAfterRun(answered, finishedInterview(), 1)).toBe(2);
    const retried = toRun(interviewRun({ kind: "interview_retry", status: "succeeded" }));
    expect(reviewAfterRun(retried, atQuestion(2), 0)).toBe(1);
    // A step resumed after a reload: what was answered before is not known.
    expect(reviewAfterRun(answered, atQuestion(3), null)).toBe(2);
  });

  it("shows no feedback after a failed step, a start, an end, or when nothing new was scored", () => {
    const failed = toRun(interviewRun({ status: "failed" }));
    expect(reviewAfterRun(failed, atQuestion(2), 0)).toBeNull();
    const started = toRun(interviewRun({ kind: "interview_start", status: "succeeded" }));
    expect(reviewAfterRun(started, atQuestion(1), null)).toBeNull();
    const ended = toRun(interviewRun({ kind: "interview_end", status: "succeeded" }));
    expect(reviewAfterRun(ended, finishedInterview(), 2)).toBeNull();
    const retriedQuestion = toRun(interviewRun({ kind: "interview_retry", status: "succeeded" }));
    expect(reviewAfterRun(retriedQuestion, atQuestion(2), 1)).toBeNull();
    expect(reviewAfterRun(answered, makeInterview(), null)).toBeNull();
  });
});

describe("helpers", () => {
  it("finds the last scored answer", () => {
    expect(lastScoredNumber(undefined)).toBe(0);
    expect(lastScoredNumber(atQuestion(3))).toBe(2);
    expect(lastScoredNumber(makeInterview({ turns: [makeTurn(1), makeTurn(2, false)] }))).toBe(1);
  });

  it("formats scores", () => {
    expect(formatScore(4)).toBe("4 / 5");
    expect(formatScore(3.6666)).toBe("3.7 / 5");
    expect(formatScore(null)).toBe("No score");
  });

  it("keys a typed answer by job, question number and the question's text", () => {
    expect(answerDraftResource(3, 2)).toBe("job:3:interview:q2");
    expect(textFingerprint("Question A")).not.toBe(textFingerprint("Question B"));
    expect(textFingerprint("Question A")).toBe(textFingerprint("Question A"));
  });
});
