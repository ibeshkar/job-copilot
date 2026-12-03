// What: the pieces of the interview practice page: the open question with the answer box,
//       the coaching feedback for one answer, the summary of a finished interview, and a
//       transcript of questions, answers and feedback.
// Why: questions and feedback are written by the model from the job posting and the user's
//      documents, so every such text is rendered as plain text (<UntrustedText>): no HTML,
//      no Markdown, no links. Scores and the STAR parts are words and icons, not colour
//      alone. Each piece has one primary action.
// Used by: InterviewView, PastSessions.

"use client";

import { Button, Progress, Textarea, Title } from "@mantine/core";
import { IconCheck, IconMinus, IconThumbDown, IconThumbUp } from "@tabler/icons-react";
import type { KeyboardEvent, ReactNode, Ref } from "react";

import { ErrorAlert, EvidenceList, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import type { AnswerFeedback, InterviewQuestion, InterviewSummary, InterviewTurn } from "./api";
import classes from "./interview.module.css";
import { formatScore, KIND_LABELS, STAR_PARTS } from "./model";

// ---------------------------------------------------------------- progress

export function InterviewProgress({ answered, total }: { answered: number; total: number }) {
  if (total <= 0) return null;
  const done = Math.min(answered, total);
  return (
    <div className={classes.progress}>
      <Progress
        value={(done / total) * 100}
        size="sm"
        aria-label={`${done} of ${total} questions answered`}
      />
      <p className={classes.muted} data-numeric>
        {done} of {total} answered
      </p>
    </div>
  );
}

// ---------------------------------------------------------------- the open question

export interface QuestionFormProps {
  number: number;
  total: number;
  question: InterviewQuestion;
  answer: string;
  onAnswerChange: (value: string) => void;
  onSubmit: () => void;
  onEnd: () => void;
  /** True while a step is running or being started: nothing can be submitted. */
  busy: boolean;
  submitting: boolean;
  /** Why the answer was not accepted (shown under the box when it is about the text). */
  error: ApiError | null;
  hasDraft: boolean;
  headingRef?: Ref<HTMLHeadingElement>;
}

export function QuestionForm({
  number,
  total,
  question,
  answer,
  onAnswerChange,
  onSubmit,
  onEnd,
  busy,
  submitting,
  error,
  hasDraft,
  headingRef,
}: QuestionFormProps) {
  const canSubmit = !busy && answer.trim().length > 0;
  const fieldError = error?.fields.text ?? null;

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && canSubmit) {
      event.preventDefault();
      onSubmit();
    }
  };

  return (
    <section
      className={classes.card}
      aria-labelledby="interview-question-heading"
      data-testid="interview-question"
    >
      <div className={classes.cardHeader}>
        <Title
          order={2}
          size="h3"
          id="interview-question-heading"
          ref={headingRef}
          tabIndex={-1}
          className={classes.heading}
        >
          Question {number}
          {total > 0 ? ` of ${total}` : ""}
        </Title>
        <span className={classes.kind}>{KIND_LABELS[question.kind] ?? "Question"}</span>
      </div>
      <UntrustedText text={question.question} as="p" className={classes.questionText} />
      {question.why ? (
        <p className={classes.muted}>
          <span className={classes.strong}>What the interviewer wants to find out:</span>{" "}
          <UntrustedText text={question.why} as="span" preserveLineBreaks={false} />
        </p>
      ) : null}
      <form
        className={classes.form}
        onSubmit={(event) => {
          event.preventDefault();
          if (canSubmit) onSubmit();
        }}
      >
        <Textarea
          label="Your answer"
          description="Answer as you would in the interview. Ctrl+Enter (⌘+Enter on a Mac) submits."
          value={answer}
          onChange={(event) => onAnswerChange(event.currentTarget.value)}
          onKeyDown={onKeyDown}
          autosize
          minRows={6}
          maxRows={18}
          disabled={busy}
          error={fieldError}
          data-testid="interview-answer"
        />
        <p className={classes.muted} role="status">
          {hasDraft && answer.trim().length > 0 && !busy
            ? "Your text is kept on this device until you submit it."
            : ""}
        </p>
        <div className={classes.actions}>
          <Button type="submit" disabled={!canSubmit} loading={submitting}>
            Submit answer
          </Button>
          <Button variant="default" onClick={onEnd} disabled={busy}>
            End interview now
          </Button>
        </div>
      </form>
    </section>
  );
}

// ---------------------------------------------------------------- feedback for one answer

function StarParts({ present }: { present: readonly string[] }) {
  return (
    <ul className={classes.star} aria-label="Parts of a complete answer (STAR)">
      {STAR_PARTS.map((part) => {
        const found = present.includes(part);
        return (
          <li key={part} data-found={found ? "true" : "false"}>
            {found ? (
              <IconCheck size={14} aria-hidden="true" />
            ) : (
              <IconMinus size={14} aria-hidden="true" />
            )}
            <span className={classes.capital}>{part}</span>
            <span className={classes.starState}>{found ? "included" : "missing"}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function FeedbackBody({ turn }: { turn: InterviewTurn }) {
  const feedback: AnswerFeedback | null | undefined = turn.feedback;
  if (!feedback) return <p className={classes.muted}>This answer has no feedback yet.</p>;
  const used = new Set(feedback.evidence_ids_used ?? []);
  const evidence = (turn.evidence ?? [])
    .filter((item) => used.has(item.chunk_id))
    .map((item) => ({
      id: item.chunk_id,
      source: item.doc_name,
      snippet: item.snippet,
      relevance: item.relevance,
    }));
  return (
    <div className={classes.feedbackBody}>
      <p className={classes.score} data-testid="feedback-score">
        <span className={classes.strong}>Score:</span>{" "}
        <span data-numeric>{formatScore(feedback.score)}</span>
      </p>
      <StarParts present={feedback.star_parts ?? []} />
      <dl className={classes.points}>
        <div>
          <dt>Does it answer the question?</dt>
          <dd>
            <UntrustedText text={feedback.relevance} as="span" />
          </dd>
        </div>
        <div>
          <dt>Is it specific?</dt>
          <dd>
            <UntrustedText text={feedback.specificity} as="span" />
          </dd>
        </div>
        <div>
          <dt>The most useful improvement</dt>
          <dd>
            <UntrustedText text={feedback.improvement} as="span" />
          </dd>
        </div>
      </dl>
      {feedback.improved_answer ? (
        <div>
          <p className={classes.fieldLabel}>A stronger version of your answer</p>
          <UntrustedText
            text={feedback.improved_answer}
            as="blockquote"
            className={classes.improved}
          />
          {evidence.length > 0 ? (
            <>
              <p className={classes.fieldLabel}>It draws on these passages from your documents</p>
              <EvidenceList items={evidence} label="Passages from your documents" lineClamp={4} />
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export interface FeedbackPanelProps {
  number: number;
  total: number;
  turn: InterviewTurn;
  next: "question" | "summary";
  onContinue: () => void;
  headingRef?: Ref<HTMLHeadingElement>;
}

export function FeedbackPanel({
  number,
  total,
  turn,
  next,
  onContinue,
  headingRef,
}: FeedbackPanelProps) {
  return (
    <section
      className={classes.card}
      aria-labelledby="interview-feedback-heading"
      data-testid="interview-feedback"
    >
      <Title
        order={2}
        size="h3"
        id="interview-feedback-heading"
        ref={headingRef}
        tabIndex={-1}
        className={classes.heading}
      >
        Feedback on question {number}
        {total > 0 ? ` of ${total}` : ""}
      </Title>
      {/* Announced when it appears; the details below are reached by reading on. */}
      <p className={classes.muted} role="status" aria-live="polite">
        Your answer was scored {formatScore(turn.feedback?.score)}. The coaching is below.
      </p>
      <div>
        <p className={classes.fieldLabel}>The question</p>
        <UntrustedText text={turn.question.question} as="p" className={classes.quoted} />
      </div>
      <div>
        <p className={classes.fieldLabel}>Your answer</p>
        <UntrustedText text={turn.answer} as="p" className={classes.quoted} />
      </div>
      <FeedbackBody turn={turn} />
      <div className={classes.actions}>
        <Button onClick={onContinue}>
          {next === "summary" ? "See the summary" : "Next question"}
        </Button>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- transcript

export function Transcript({ turns, label }: { turns: readonly InterviewTurn[]; label: string }) {
  if (turns.length === 0) return <p className={classes.muted}>No answers were given.</p>;
  return (
    <ol className={classes.transcript} aria-label={label}>
      {turns.map((turn, index) => (
        <li key={index}>
          <details className={classes.turn}>
            <summary>
              <span className={classes.strong}>Question {index + 1}</span>
              <span className={classes.muted} data-numeric>
                {turn.feedback ? formatScore(turn.feedback.score) : "not scored"}
              </span>
            </summary>
            <div className={classes.turnBody}>
              <UntrustedText text={turn.question.question} as="p" className={classes.strong} />
              <div>
                <p className={classes.fieldLabel}>Your answer</p>
                <UntrustedText
                  text={turn.answer}
                  as="p"
                  className={classes.quoted}
                  fallback={<p className={classes.muted}>(no answer)</p>}
                />
              </div>
              <FeedbackBody turn={turn} />
            </div>
          </details>
        </li>
      ))}
    </ol>
  );
}

// ---------------------------------------------------------------- summary

function SummaryList({ title, items }: { title: string; items: readonly string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className={classes.fieldLabel}>{title}</p>
      <ul className={classes.plainList}>
        {items.map((item, index) => (
          <li key={index}>
            <UntrustedText text={item} as="span" />
          </li>
        ))}
      </ul>
    </div>
  );
}

export interface SummaryPanelProps {
  summary: InterviewSummary | null;
  overallScore: number | null;
  endedEarly: boolean;
  answered: number;
  turns: readonly InterviewTurn[];
  /** The rating the user gave in this visit, if any. */
  rated: 1 | -1 | null;
  onRate: (rating: 1 | -1) => void;
  rating: boolean;
  rateError: ApiError | null;
  /** The primary action ("Start a new practice interview"). */
  action: ReactNode;
  headingRef?: Ref<HTMLHeadingElement>;
}

export function SummaryPanel({
  summary,
  overallScore,
  endedEarly,
  answered,
  turns,
  rated,
  onRate,
  rating,
  rateError,
  action,
  headingRef,
}: SummaryPanelProps) {
  return (
    <section
      className={classes.card}
      aria-labelledby="interview-summary-heading"
      data-testid="interview-summary"
    >
      <Title
        order={2}
        size="h3"
        id="interview-summary-heading"
        ref={headingRef}
        tabIndex={-1}
        className={classes.heading}
      >
        Interview summary
      </Title>
      {summary === null ? (
        <p>
          You ended the interview before answering a question, so there is nothing to summarise.
        </p>
      ) : (
        <>
          <p className={classes.score} data-testid="summary-score">
            <span className={classes.strong}>Average score:</span>{" "}
            <span data-numeric>{formatScore(overallScore)}</span>{" "}
            <span className={classes.muted}>
              over {answered} {answered === 1 ? "answer" : "answers"}
              {endedEarly ? " (ended early)" : ""}
            </span>
          </p>
          <SummaryList title="What went well" items={summary.strongest_areas} />
          <SummaryList title="Practise most" items={summary.weakest_areas} />
          <SummaryList title="Before the real interview" items={summary.next_steps} />
          <details className={classes.turn}>
            <summary>
              <span className={classes.strong}>Questions, your answers and the feedback</span>
            </summary>
            <div className={classes.turnBody}>
              <Transcript turns={turns} label="This interview" />
            </div>
          </details>
          <div className={classes.rating}>
            <p className={classes.fieldLabel} id="interview-rating-label">
              Was this feedback useful?
            </p>
            <div className={classes.actions} role="group" aria-labelledby="interview-rating-label">
              <Button
                variant="default"
                size="xs"
                leftSection={<IconThumbUp size={14} aria-hidden="true" />}
                onClick={() => onRate(1)}
                aria-pressed={rated === 1}
                disabled={rating}
              >
                Useful
              </Button>
              <Button
                variant="default"
                size="xs"
                leftSection={<IconThumbDown size={14} aria-hidden="true" />}
                onClick={() => onRate(-1)}
                aria-pressed={rated === -1}
                disabled={rating}
              >
                Not useful
              </Button>
            </div>
            <p className={classes.muted} role="status" data-testid="rating-status">
              {rated !== null
                ? `Saved: you rated this feedback “${rated === 1 ? "useful" : "not useful"}”.`
                : ""}
            </p>
            <ErrorAlert error={rateError} title="Couldn't save your rating" />
          </div>
        </>
      )}
      <div className={classes.actions}>{action}</div>
    </section>
  );
}
