// What: the interview practice page for one job: start a practice interview, answer the open
//       question, read the coaching, go on to the next question, end and read the summary,
//       rate it, and read earlier interviews again.
// Why: every step that calls the model is a run on the server; this page starts it with one
//      idempotency key per click, follows it, and reads the interview again when it has
//      finished. Where the interview stands always comes from the server, so a reload shows
//      the same open question (or the run that is still scoring an answer) and never submits
//      an answer twice. A typed answer is kept in this browser until the server accepted it.
//      An interrupted step offers "Continue" only when the server says one can be continued.
// Used by: src/app/(app)/board/[jobId]/interview/page.tsx.

"use client";

import { Button, Skeleton } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  CompanyLogo,
  ConfirmDialog,
  EmptyState,
  ErrorAlert,
  LinkButton,
  PageHeader,
  RunProgress,
  UntrustedText,
} from "@/components";
import { useRunSettled } from "@/features/chat/useRunSettled";
import { draftKey, useDraftAutosave, useStartRun, useTrackedRun, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";

import {
  endInterview,
  fetchInterview,
  fetchJob,
  interviewKeys,
  interviewSubject,
  rateInterview,
  retryInterview,
  startInterview,
  submitAnswer,
  type Interview,
  type InterviewStepResult,
  type JobDetail,
} from "./api";
import classes from "./interview.module.css";
import {
  answerDraftResource,
  lastScoredNumber,
  reviewAfterRun,
  RUN_TITLES,
  screenFor,
  textFingerprint,
} from "./model";
import { FeedbackPanel, InterviewProgress, QuestionForm, SummaryPanel } from "./panels";
import { OtherInterviews, PastSessions } from "./PastSessions";

export interface InterviewViewProps {
  /** The job from the address, or null when the address holds no valid job number. */
  jobId: number | null;
}

const APPLICATIONS_CRUMB = { label: "Applications", href: "/board" };

function jobHref(jobId: number): string {
  return `/board/${jobId}`;
}

function JobMissing() {
  return (
    <>
      <PageHeader
        title="Interview practice"
        breadcrumbs={[APPLICATIONS_CRUMB, { label: "Interview practice" }]}
      />
      <EmptyState
        title="This job doesn't exist any more"
        description="It may have been deleted, or the link is from another account."
        action={<LinkButton href="/board">Go to the board</LinkButton>}
      />
    </>
  );
}

export function InterviewView({ jobId }: InterviewViewProps) {
  if (jobId === null) return <JobMissing />;
  return <InterviewForJob key={jobId} jobId={jobId} />;
}

function InterviewForJob({ jobId }: { jobId: number }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const headingRef = useRef<HTMLHeadingElement>(null);
  // What the page knew when the step in progress was started here.
  const submitted = useRef<{ number: number; answeredBefore: number } | null>(null);

  const [answer, setAnswer] = useState("");
  const [reviewing, setReviewing] = useState<number | null>(null);
  const [rated, setRated] = useState<1 | -1 | null>(null);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [focusTick, setFocusTick] = useState(0);

  // ------------------------------------------------------------ data

  const interviewKey = interviewKeys.interview(jobId);
  const interview = useQuery<Interview, ApiError>({
    queryKey: interviewKey,
    queryFn: ({ signal }) => fetchInterview(jobId, signal),
  });
  const job = useQuery<JobDetail, ApiError>({
    queryKey: interviewKeys.job(jobId),
    queryFn: ({ signal }) => fetchJob(jobId, signal),
  });

  const refresh = useCallback(
    () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: interviewKeys.interview(jobId) }),
        queryClient.invalidateQueries({ queryKey: interviewKeys.overview }),
      ]),
    [queryClient, jobId],
  );

  // ------------------------------------------------------------ the run of this interview

  const tracked = useTrackedRun<InterviewStepResult>(interviewSubject(jobId), {
    initialRun: interview.data?.latest_run,
  });
  const run = tracked.run;
  const runActive = tracked.isActive || tracked.isLoading;

  const settling = useRunSettled({
    run,
    active: runActive,
    known: interview.data ? (interview.data.latest_run ?? null) : undefined,
    refresh,
    onSettled: (finished) => {
      const fresh = queryClient.getQueryData<Interview>(interviewKeys.interview(jobId));
      const sent = submitted.current;
      submitted.current = null;
      // The typed answer leaves the box once the interview moved past its question.
      const sameQuestionOpen =
        sent !== null && fresh?.stage === "question" && fresh.number === sent.number;
      if (!sameQuestionOpen) setAnswer("");
      // Show the coaching only for the step that is the interview's newest one.
      const isNewest = fresh?.latest_run?.id === finished.id;
      setReviewing(isNewest ? reviewAfterRun(finished, fresh, sent?.answeredBefore ?? null) : null);
      if (finished.kind === "interview_start") setRated(null);
      setFocusTick((count) => count + 1);
    },
  });

  const screen = screenFor(interview.data, reviewing);
  const draft = useDraftAutosave(
    screen.kind === "question"
      ? draftKey({
          userId: user.id,
          resource: answerDraftResource(jobId, screen.number),
          revision: textFingerprint(screen.question.question),
        })
      : null,
    answer,
    { onRestore: (value) => setAnswer(value) },
  );

  const onStartError = (error: ApiError): void => {
    // The interview is somewhere else than this page thought: show where it is now.
    if (error.status === 409) void refresh();
  };

  const starter = useStartRun<void, InterviewStepResult>({
    start: (_variables, context) => startInterview(jobId, context),
    onStarted: tracked.track,
    onError: onStartError,
  });
  const answerer = useStartRun<{ text: string; number: number }, InterviewStepResult>({
    start: (variables, context) =>
      submitAnswer({ jobId, text: variables.text, questionNumber: variables.number }, context),
    onStarted: (started) => {
      // Accepted: the server has the answer now, so the copy kept in this browser can go.
      draft.clear();
      tracked.track(started);
    },
    onError: onStartError,
  });
  const ender = useStartRun<void, InterviewStepResult>({
    start: (_variables, context) => endInterview(jobId, context),
    onStarted: (started) => {
      setConfirmEnd(false);
      draft.clear(); // text typed for the open question is not submitted, and not kept
      tracked.track(started);
    },
    onError: onStartError,
  });
  const retrier = useStartRun<void, InterviewStepResult>({
    start: (_variables, context) => retryInterview(jobId, context),
    onStarted: tracked.track,
    onError: onStartError,
  });

  const rate = useMutation<void, ApiError, 1 | -1>({
    mutationFn: (rating) => rateInterview(jobId, rating),
    onSuccess: (_data, rating) => setRated(rating),
  });

  // ------------------------------------------------------------ derived state

  const starting =
    starter.isStarting || answerer.isStarting || ender.isStarting || retrier.isStarting;
  const busy = runActive || settling || starting;

  useEffect(() => {
    if (focusTick > 0) headingRef.current?.focus();
  }, [focusTick]);

  // ------------------------------------------------------------ actions

  const resetErrors = (): void => {
    starter.reset();
    answerer.reset();
    ender.reset();
    retrier.reset();
  };

  const start = (): void => {
    resetErrors();
    submitted.current = null;
    setReviewing(null);
    starter.start();
  };

  const submit = (): void => {
    if (screen.kind !== "question") return;
    resetErrors();
    submitted.current = {
      number: screen.number,
      answeredBefore: lastScoredNumber(interview.data),
    };
    answerer.start({ text: answer.trim(), number: screen.number });
  };

  const retry = (): void => {
    resetErrors();
    submitted.current = { number: 0, answeredBefore: lastScoredNumber(interview.data) };
    retrier.start();
  };

  const continueAfterFeedback = (): void => {
    setReviewing(null);
    setFocusTick((count) => count + 1);
  };

  // ------------------------------------------------------------ render

  if (interview.error?.isNotFound) return <JobMissing />;

  const startButton = (label: string) => (
    <Button onClick={start} loading={starter.isStarting} disabled={busy && !starter.isStarting}>
      {label}
    </Button>
  );

  const jobLine = job.data ? (
    <>
      For <UntrustedText text={job.data.title} as="span" preserveLineBreaks={false} />
      {job.data.company ? (
        <>
          {" at "}
          <CompanyLogo
            name={job.data.company_known ? job.data.company : null}
            domain={job.data.company_domain}
            size={24}
            inline
          />
          <UntrustedText text={job.data.company} as="span" preserveLineBreaks={false} />
        </>
      ) : null}
      . Answer questions written for this job and get coaching on each answer.
    </>
  ) : (
    "Answer questions written for this job and get coaching on each answer."
  );

  const answeredCount =
    screen.kind === "feedback"
      ? screen.number
      : screen.kind === "question"
        ? screen.number - 1
        : (interview.data?.answered ?? 0);
  const showProgress =
    screen.kind === "question" || screen.kind === "feedback" || screen.kind === "interrupted";

  return (
    <>
      <PageHeader
        title="Interview practice"
        description={jobLine}
        breadcrumbs={[
          APPLICATIONS_CRUMB,
          { label: job.data?.title ?? "Job", href: jobHref(jobId) },
          { label: "Interview practice" },
        ]}
        secondaryActions={
          <LinkButton href={jobHref(jobId)} variant="default">
            Back to the job
          </LinkButton>
        }
      />
      <div className={classes.layout} data-testid="interview" data-screen={screen.kind}>
        {interview.error ? (
          <ErrorAlert
            error={interview.error}
            title="Couldn't load the interview"
            onRetry={() => void interview.refetch()}
          />
        ) : null}

        {showProgress ? (
          <InterviewProgress answered={answeredCount} total={interview.data?.total ?? 0} />
        ) : null}

        <RunProgress
          run={run}
          title={RUN_TITLES[run?.kind ?? ""] ?? "Working"}
          pollError={tracked.pollError}
          hideWhenSucceeded
          headingLevel={2}
        />

        {screen.kind === "loading" && !interview.error ? (
          <div role="status" aria-label="Loading the interview">
            <Skeleton height={28} width="40%" mb="sm" />
            <Skeleton height={120} />
          </div>
        ) : null}

        {screen.kind === "unavailable" ? (
          <EmptyState
            title="Finish the fit analysis first"
            description={screen.message}
            action={<LinkButton href={jobHref(jobId)}>Open the job</LinkButton>}
          />
        ) : null}

        {screen.kind === "not_started" ? (
          <EmptyState
            title="Practise the interview for this job"
            description={`You get ${interview.data?.total ?? 5} questions written from this job's posting and your fit analysis, one at a time. Each answer is scored with concrete coaching, and a summary follows at the end. You can stop at any point.`}
            action={startButton("Start practice interview")}
          />
        ) : null}
        {screen.kind === "not_started" ? (
          <ErrorAlert error={starter.error} title="Couldn't start the interview" />
        ) : null}

        {screen.kind === "question" ? (
          <>
            <QuestionForm
              number={screen.number}
              total={screen.total}
              question={screen.question}
              answer={answer}
              onAnswerChange={setAnswer}
              onSubmit={submit}
              onEnd={() => setConfirmEnd(true)}
              busy={busy}
              submitting={answerer.isStarting}
              error={answerer.error}
              hasDraft={draft.hasDraft}
              headingRef={headingRef}
            />
            {answerer.error && answerer.error.fields.text === undefined ? (
              <ErrorAlert error={answerer.error} title="Your answer wasn't submitted" hideFields />
            ) : null}
          </>
        ) : null}

        {screen.kind === "feedback" ? (
          <FeedbackPanel
            number={screen.number}
            total={screen.total}
            turn={screen.turn}
            next={screen.next}
            onContinue={continueAfterFeedback}
            headingRef={headingRef}
          />
        ) : null}

        {screen.kind === "interrupted" ? (
          <section
            className={classes.card}
            aria-labelledby="interview-interrupted-heading"
            data-testid="interview-interrupted"
          >
            <h2
              id="interview-interrupted-heading"
              ref={headingRef}
              tabIndex={-1}
              className={classes.interruptedHeading}
            >
              A step didn&apos;t finish
            </h2>
            <p>
              Your answers are saved, including the one you just submitted. Continue picks the
              interview up from its last saved step; nothing is asked or scored twice.
            </p>
            <ErrorAlert error={retrier.error} title="Couldn't continue the interview" />
            <div className={classes.actions}>
              <Button
                onClick={retry}
                loading={retrier.isStarting}
                disabled={busy && !retrier.isStarting}
              >
                Continue the interview
              </Button>
            </div>
          </section>
        ) : null}

        {screen.kind === "summary" ? (
          <>
            <SummaryPanel
              summary={screen.summary}
              overallScore={screen.overallScore}
              endedEarly={screen.endedEarly}
              answered={screen.answered}
              turns={interview.data?.turns ?? []}
              rated={rated}
              onRate={(rating) => rate.mutate(rating)}
              rating={rate.isPending}
              rateError={rate.error}
              action={startButton("Start a new practice interview")}
              headingRef={headingRef}
            />
            <ErrorAlert error={starter.error} title="Couldn't start the interview" />
          </>
        ) : null}

        {interview.data && screen.kind !== "unavailable" ? (
          <PastSessions jobId={jobId} past={interview.data.past} />
        ) : null}
        <OtherInterviews currentJobId={jobId} />
      </div>

      <ConfirmDialog
        opened={confirmEnd}
        onClose={() => {
          setConfirmEnd(false);
          ender.reset();
        }}
        onConfirm={() => {
          resetErrors();
          submitted.current = null;
          ender.start();
        }}
        title="End the interview now?"
        confirmLabel="End interview"
        loading={ender.isStarting}
        error={ender.error}
      >
        The answers you gave so far are summarised. The open question stays unanswered, and text you
        typed for it is not submitted.
      </ConfirmDialog>
    </>
  );
}
