// What: the Interview prep page: every application in the Interview stage with its logo,
//       role, planned interview, last practice interview and score, and Start practice or
//       Continue (the practice page of that job); below, practice for jobs in other stages.
// Why: one place to prepare for the interviews that are coming. Read only: the board and
//      GET /interview/sessions; starting practice happens on the job's own practice page.
// Used by: src/app/(app)/interview/page.tsx.

"use client";

import { Skeleton } from "@mantine/core";
import { IconCalendarEvent, IconMessageCircleQuestion, IconTrophy } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import {
  CompanyLogo,
  EmptyState,
  ErrorAlert,
  Icon,
  LinkButton,
  PageHeader,
  StageChip,
  UntrustedText,
} from "@/components";
import { boardKeys, fetchBoard, type Board } from "@/features/board/api";
import { dueText } from "@/features/overview/model";
import type { ApiError } from "@/lib/api";

import { fetchInterviewOverview, interviewKeys, type InterviewOverview } from "./api";
import { formatDate, formatScore } from "./model";
import { interviewHref, overviewStatus } from "./PastSessions";
import classes from "./prep.module.css";
import { otherPractice, practiceAction, prepRows, type PrepRow } from "./prep";

function LastPractice({ practice }: { practice: InterviewOverview | null }) {
  if (!practice || (practice.finished_count === 0 && !practice.can_resume)) {
    return <span className={classes.muted}>No practice yet</span>;
  }
  return (
    <span className={classes.practice}>
      {practice.last_score !== null && practice.last_score !== undefined ? (
        <span className={classes.score} data-numeric>
          <Icon icon={IconTrophy} size={14} />
          {formatScore(practice.last_score)}
        </span>
      ) : null}
      <span className={classes.muted} data-numeric>
        {overviewStatus(practice)}
        {practice.last_finished_at ? ` · ${formatDate(practice.last_finished_at)}` : ""}
      </span>
    </span>
  );
}

function PrepCard({ row, now }: { row: PrepRow; now: Date }) {
  const action = practiceAction(row.practice);
  return (
    <li className={classes.card} data-testid="prep-row">
      <CompanyLogo name={row.company} domain={row.companyDomain} size={40} />
      <div className={classes.main}>
        <Link href={`/board/${row.jobId}`} className={classes.title}>
          <UntrustedText as="span" text={row.title} preserveLineBreaks={false} />
        </Link>
        <span className={classes.company}>
          <UntrustedText as="span" text={row.company} preserveLineBreaks={false} />
        </span>
        <span className={classes.when} data-planned={row.interviewAt ? true : undefined}>
          <Icon icon={IconCalendarEvent} size={16} />
          {row.interviewAt ? (
            <time dateTime={row.interviewAt}>{dueText(row.interviewAt, row.timed, now)}</time>
          ) : (
            "No interview date yet"
          )}
          {row.nextAction && row.interviewAt ? (
            <span className={classes.muted}>
              {" · "}
              <UntrustedText as="span" text={row.nextAction} preserveLineBreaks={false} />
            </span>
          ) : null}
        </span>
      </div>
      <div className={classes.side}>
        <LastPractice practice={row.practice} />
        <LinkButton
          href={interviewHref(row.jobId)}
          size="sm"
          variant={action === "Continue" ? "filled" : "default"}
          aria-label={`${action}: ${row.title}`}
        >
          {action}
        </LinkButton>
      </div>
    </li>
  );
}

export function InterviewPrepView() {
  const [now] = useState(() => new Date());
  const board = useQuery<Board, ApiError>({
    queryKey: boardKeys.board,
    queryFn: ({ signal }) => fetchBoard(signal),
  });
  const practice = useQuery<InterviewOverview[], ApiError>({
    queryKey: interviewKeys.overview,
    queryFn: ({ signal }) => fetchInterviewOverview(signal),
  });
  const rows = board.data ? prepRows(board.data, practice.data ?? []) : [];
  const others = board.data ? otherPractice(board.data, practice.data ?? []) : [];
  const loading = board.isPending || practice.isPending;

  return (
    <div className={classes.page} data-testid="interview-prep">
      <PageHeader
        title="Interview prep"
        description="Practise for the applications in the Interview stage."
        secondaryActions={
          <LinkButton href="/board?stage=interview" variant="default">
            Open on the board
          </LinkButton>
        }
      />
      <ErrorAlert
        error={board.error ?? practice.error}
        title="Couldn't load your interviews"
        onRetry={() => {
          void board.refetch();
          void practice.refetch();
        }}
      />
      {loading ? (
        <div className={classes.list}>
          <Skeleton height={88} radius="md" />
          <Skeleton height={88} radius="md" />
        </div>
      ) : null}
      {!loading && board.data && rows.length === 0 ? (
        <EmptyState
          icon={<Icon icon={IconMessageCircleQuestion} size={22} />}
          title="No application is in the Interview stage"
          description="When you move a card to Interview, or an invitation email moves it, it shows here with a practice interview for that role."
          action={<LinkButton href="/board">Go to Applications</LinkButton>}
        />
      ) : null}
      {rows.length ? (
        <section aria-labelledby="prep-heading" className={classes.section}>
          <h2 id="prep-heading" className={classes.heading}>
            <StageChip stage="interview" size="sm" />
            <span className={classes.count} data-numeric>
              {rows.length} {rows.length === 1 ? "application" : "applications"}
            </span>
          </h2>
          <ul className={classes.list}>
            {rows.map((row) => (
              <PrepCard key={row.jobId} row={row} now={now} />
            ))}
          </ul>
        </section>
      ) : null}
      {others.length ? (
        <section aria-labelledby="other-practice-heading" className={classes.section}>
          <h2 id="other-practice-heading" className={classes.heading}>
            Practice for other applications
          </h2>
          <ul className={classes.list}>
            {others.map((row) => (
              <PrepCard
                key={row.job_id}
                now={now}
                row={{
                  jobId: row.job_id,
                  title: row.title,
                  company: row.company,
                  companyDomain: row.company_domain ?? null,
                  interviewAt: null,
                  timed: false,
                  nextAction: null,
                  practice: row,
                }}
              />
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
