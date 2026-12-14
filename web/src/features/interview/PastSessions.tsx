// What: the finished practice interviews of this job (each can show its transcript), and the
//       interview practice of the user's other jobs as links.
// Why: practice is only useful if earlier feedback can be read again, and an unfinished
//      interview for another job should be one click away. A transcript is loaded when the
//      user opens it, not before.
// Used by: InterviewView.

"use client";

import { Button, Loader, Title, VisuallyHidden } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { CompanyLogo, ErrorAlert, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import {
  fetchInterviewOverview,
  fetchSavedInterview,
  interviewKeys,
  type InterviewOverview,
  type SavedInterview,
  type SavedInterviewSummary,
} from "./api";
import classes from "./interview.module.css";
import { formatDate, formatScore } from "./model";
import { Transcript } from "./panels";

export function interviewHref(jobId: number): string {
  return `/board/${jobId}/interview`;
}

function PastSession({ jobId, session }: { jobId: number; session: SavedInterviewSummary }) {
  const [opened, setOpened] = useState(false);
  const detail = useQuery<SavedInterview, ApiError>({
    queryKey: interviewKeys.session(jobId, session.id),
    queryFn: ({ signal }) => fetchSavedInterview(jobId, session.id, signal),
    enabled: opened,
    staleTime: Infinity, // a finished interview never changes
  });
  const when = formatDate(session.created_at);
  const panelId = `past-interview-${session.id}`;
  return (
    <li className={classes.pastItem} data-testid="past-session">
      <div className={classes.pastRow}>
        <div>
          <p className={classes.strong}>{when}</p>
          <p className={classes.muted} data-numeric>
            {session.answered} {session.answered === 1 ? "answer" : "answers"} · average{" "}
            {formatScore(session.overall_score)}
          </p>
        </div>
        <Button
          variant="default"
          size="xs"
          onClick={() => setOpened((value) => !value)}
          aria-expanded={opened}
          aria-controls={panelId}
          aria-label={`${opened ? "Hide" : "Show"} the transcript of the interview from ${when}`}
        >
          {opened ? "Hide transcript" : "Show transcript"}
        </Button>
      </div>
      <div id={panelId} hidden={!opened}>
        {opened ? (
          <>
            {detail.isPending ? (
              <p className={classes.muted} role="status">
                <Loader size="xs" aria-hidden="true" /> Loading the transcript…
              </p>
            ) : null}
            <ErrorAlert
              error={detail.error}
              title="Couldn't load this interview"
              onRetry={() => void detail.refetch()}
            />
            {detail.data ? (
              <Transcript turns={detail.data.turns} label={`Interview from ${when}`} />
            ) : null}
          </>
        ) : null}
      </div>
    </li>
  );
}

export function PastSessions({ jobId, past }: { jobId: number; past: SavedInterviewSummary[] }) {
  return (
    <section className={classes.section} aria-labelledby="past-interviews-heading">
      <Title order={2} size="h4" id="past-interviews-heading" className={classes.heading}>
        Earlier practice interviews for this job
      </Title>
      {past.length === 0 ? (
        <p className={classes.muted}>
          None yet. A finished interview is kept here with its feedback.
        </p>
      ) : (
        <ul className={classes.pastList}>
          {past.map((session) => (
            <PastSession key={session.id} jobId={jobId} session={session} />
          ))}
        </ul>
      )}
    </section>
  );
}

export function overviewStatus(row: InterviewOverview): string {
  const finished =
    row.finished_count > 0
      ? `${row.finished_count} finished, last average ${formatScore(row.last_score)}`
      : "";
  switch (row.stage) {
    case "question":
      return [`Question ${row.number} of ${row.total} is open`, finished]
        .filter(Boolean)
        .join(" · ");
    case "interrupted":
      return ["A step was interrupted; it can be continued", finished].filter(Boolean).join(" · ");
    case "unavailable":
      return "Needs the job's fit analysis first";
    default:
      return finished || "Not started";
  }
}

/** Interview practice for the user's other jobs; unfinished ones come first (server order). */
export function OtherInterviews({ currentJobId }: { currentJobId: number }) {
  const overview = useQuery<InterviewOverview[], ApiError>({
    queryKey: interviewKeys.overview,
    queryFn: ({ signal }) => fetchInterviewOverview(signal),
  });
  const others = (overview.data ?? []).filter((row) => row.job_id !== currentJobId);
  if (overview.isPending || (overview.data && others.length === 0)) return null;
  return (
    <section className={classes.section} aria-labelledby="other-interviews-heading">
      <Title order={2} size="h4" id="other-interviews-heading" className={classes.heading}>
        Practice for your other jobs
      </Title>
      <ErrorAlert
        error={overview.error}
        title="Couldn't load your other interviews"
        onRetry={() => void overview.refetch()}
      />
      <ul className={classes.pastList}>
        {others.map((row) => (
          <li key={row.job_id} className={`${classes.pastItem} ${classes.otherItem}`}>
            <CompanyLogo name={row.company || null} domain={row.company_domain} size={32} />
            <div className={classes.otherText}>
              <Link href={interviewHref(row.job_id)} className={classes.otherLink}>
                <UntrustedText text={row.title} as="span" preserveLineBreaks={false} />
                {row.can_resume ? <VisuallyHidden>: resume</VisuallyHidden> : null}
              </Link>
              {row.company ? (
                <UntrustedText
                  text={row.company}
                  as="span"
                  preserveLineBreaks={false}
                  className={classes.muted}
                />
              ) : null}
              <p className={classes.muted} data-numeric>
                {overviewStatus(row)}
              </p>
            </div>
            {row.can_resume ? <span className={classes.resume}>Resume</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
