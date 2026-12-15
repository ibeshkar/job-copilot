// What: the Overview page: a tile per board stage (each opens the board filtered to it),
//       "Needs your attention" (Gmail reviews, applications at a review step, failed runs),
//       "Upcoming interviews", "Next actions", "Recent changes" with Undo on the latest move
//       of a card, the saved searches with their new results, and for a new account the three
//       first steps with their progress. A sixth tile, "New jobs today", counts the jobs the
//       daily saved searches found today that the user hasn't opened yet; it opens Find jobs
//       on the search with the most of them, filtered to New.
// Why: the landing page after sign-in answers "what should I do now?" from stored data only
//      (GET /insights/overview and /insights/activity; no model call). The stage numbers are
//      the board's own. Every company and role is text from outside: shown through
//      <UntrustedText>, never as HTML.
// Used by: src/app/(app)/overview/page.tsx.

"use client";

import { Button, Progress, VisuallyHidden } from "@mantine/core";
import {
  IconAlertTriangle,
  IconArrowBackUp,
  IconBrandGmail,
  IconCalendarEvent,
  IconCheck,
  IconChecklist,
  IconChevronRight,
  IconCircleDashed,
  IconClipboardCheck,
  IconFileText,
  IconMail,
  IconSearch,
  IconSparkles,
  type TablerIcon,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState } from "react";

import {
  CompanyLogo,
  ErrorAlert,
  Icon,
  LinkButton,
  PageHeader,
  StageChip,
  StageDot,
  UntrustedText,
} from "@/components";
import { undoMove } from "@/features/board/api";
import { useGmailStatus } from "@/features/gmail/queries";
import { fetchOnboarding, onboardingKeys } from "@/features/onboarding/api";
import type { ApiError } from "@/lib/api";
import { boardStageStyles } from "@/theme";
import { useMatchMedia } from "@/lib/media";

import {
  fetchActivity,
  fetchOverview,
  overviewKeys,
  type ActivityItem,
  type Overview,
} from "./api";
import {
  agoText,
  attentionLine,
  dueText,
  isOverdue,
  itemHref,
  needsAttention,
  nextActions,
  recentChanges,
  setupSteps,
  SOURCE_LABELS,
  stageOf,
  upcomingInterviews,
} from "./model";
import classes from "./overview.module.css";

function Section({
  id,
  title,
  count,
  children,
  action,
}: {
  id: string;
  title: string;
  count?: number;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <section className={classes.panel} aria-labelledby={id} data-testid={`overview-${id}`}>
      <div className={classes.panelHead}>
        <h2 className={classes.panelTitle} id={id}>
          {title}
          {count !== undefined && count > 0 ? (
            <span className={classes.count} data-numeric>
              {count}
            </span>
          ) : null}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className={classes.empty}>{children}</p>;
}

/** "New jobs today": opens Find jobs on the daily search with the most new jobs, filtered. */
function NewJobsTile({ overview }: { overview: Overview }) {
  return (
    <Link
      href={
        overview.new_jobs_search_id !== null && overview.new_jobs_search_id !== undefined
          ? `/jobs?search=${overview.new_jobs_search_id}&new=1`
          : "/jobs"
      }
      className={classes.tile}
      data-testid="overview-new-jobs"
      aria-label={`New jobs today ${overview.new_jobs_today}: show them in Find jobs`}
    >
      <span className={classes.tileLabel}>
        <Icon icon={IconSparkles} size={16} /> New jobs today
      </span>{" "}
      <span className={classes.tileNumber} data-numeric>
        {overview.new_jobs_today}
      </span>
    </Link>
  );
}

function StageTiles({ overview }: { overview: Overview }) {
  return (
    <nav aria-label="Applications by stage" className={classes.tiles}>
      {overview.stages.map((stage) => (
        <Link
          key={stage.status}
          href={`/board?stage=${stage.status}`}
          className={classes.tile}
          data-testid="overview-stage"
          data-stage={stage.status}
          aria-label={`${stage.status === "rejected" ? "Closed" : boardStageStyles[stage.status].label} ${stage.count}: show them on the board`}
        >
          <StageDot
            stage={stage.status}
            size="sm"
            label={stage.status === "rejected" ? "Closed" : undefined}
          />{" "}
          <span className={classes.tileNumber} data-numeric>
            {stage.count}
          </span>
        </Link>
      ))}
      <NewJobsTile overview={overview} />
    </nav>
  );
}

function JobLine({ item }: { item: ActivityItem }) {
  if (!item.job) return null;
  return (
    <span className={classes.jobLine}>
      <UntrustedText as="span" text={item.job.title} preserveLineBreaks={false} />
      {" · "}
      <UntrustedText as="span" text={item.job.company} preserveLineBreaks={false} />
    </span>
  );
}

const ATTENTION_ICONS: Record<string, TablerIcon> = {
  gmail_review: IconMail,
  approval: IconClipboardCheck,
  run_failed: IconAlertTriangle,
};

function AttentionRow({ item, now }: { item: ActivityItem; now: Date }) {
  const { company, text } = attentionLine(item);
  return (
    <li>
      <Link href={itemHref(item)} className={classes.row} data-kind={item.kind}>
        <span className={classes.rowIcon} data-tone={item.kind === "run_failed" ? "red" : "amber"}>
          <Icon icon={ATTENTION_ICONS[item.kind] ?? IconChecklist} size={20} />
        </span>
        <span className={classes.rowText}>
          <span className={classes.rowTitle}>
            {company ? (
              <>
                <UntrustedText as="span" text={company} preserveLineBreaks={false} />
                {`: ${text}`}
              </>
            ) : (
              text
            )}
          </span>
          <span className={classes.rowMeta}>
            {item.kind === "gmail_review" ? (
              <UntrustedText as="span" text={item.title} preserveLineBreaks={false} />
            ) : item.job ? (
              <JobLine item={item} />
            ) : item.error_message ? (
              <UntrustedText as="span" text={item.error_message} preserveLineBreaks={false} />
            ) : null}
            {" · "}
            <time dateTime={item.at}>{agoText(item.at, now)}</time>
          </span>
        </span>
        <Icon icon={IconChevronRight} size={16} className={classes.chevron} />
      </Link>
    </li>
  );
}

function DueRow({ item, now, interview }: { item: ActivityItem; now: Date; interview?: boolean }) {
  const overdue = isOverdue(item, now);
  return (
    <li>
      <Link href={itemHref(item)} className={classes.row} data-kind={item.kind}>
        {item.job ? (
          <CompanyLogo name={item.job.company} domain={item.job.company_domain} size={32} />
        ) : null}
        <span className={classes.rowText}>
          <span className={classes.rowTitle}>
            {interview ? (
              <JobLine item={item} />
            ) : (
              <UntrustedText as="span" text={item.title} preserveLineBreaks={false} />
            )}
          </span>
          <span className={classes.rowMeta}>
            <Icon icon={IconCalendarEvent} size={14} />
            <time dateTime={item.at} data-overdue={overdue || undefined} className={classes.due}>
              {overdue ? "Overdue · " : ""}
              {dueText(item.at, item.detail === "timed", now)}
            </time>
            {!interview && item.job ? (
              <>
                {" · "}
                <JobLine item={item} />
              </>
            ) : null}
          </span>
        </span>
        <Icon icon={IconChevronRight} size={16} className={classes.chevron} />
      </Link>
    </li>
  );
}

function ChangeRow({
  item,
  now,
  onUndo,
  undoing,
}: {
  item: ActivityItem;
  now: Date;
  onUndo: (item: ActivityItem) => void;
  undoing: boolean;
}) {
  const from = stageOf(item.from_status);
  const to = stageOf(item.to_status);
  return (
    <li
      className={classes.change}
      data-testid="overview-change"
      data-undone={item.undone || undefined}
    >
      {item.job ? (
        <CompanyLogo name={item.job.company} domain={item.job.company_domain} size={32} />
      ) : null}
      <span className={classes.rowText}>
        <Link href={itemHref(item)} className={classes.rowTitle}>
          <JobLine item={item} />
        </Link>
        <span className={classes.rowMeta}>
          <StageChip stage={from} size="sm" />
          <span aria-hidden="true">→</span>
          <VisuallyHidden> to </VisuallyHidden>
          <StageChip stage={to} size="sm" />
          <span>
            {SOURCE_LABELS[item.source ?? ""] ?? "Moved"} ·{" "}
            <time dateTime={item.at}>{agoText(item.at, now)}</time>
            {item.undone ? " · undone" : ""}
          </span>
        </span>
      </span>
      {item.can_undo && item.job ? (
        <span className={classes.undo}>
          <Button
            size="xs"
            variant="default"
            leftSection={<Icon icon={IconArrowBackUp} size={14} />}
            onClick={() => onUndo(item)}
            loading={undoing}
            aria-label={`Undo: ${item.job.title} back to ${boardStageStyles[from].label}`}
          >
            Undo
          </Button>
        </span>
      ) : null}
    </li>
  );
}

function FirstSteps({ overview, compact }: { overview: Overview; compact: boolean }) {
  const onboarding = useQuery({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });
  const gmail = useGmailStatus();
  if (!onboarding.data || !gmail.data) return null;
  const steps = setupSteps({
    hasDocuments: onboarding.data.has_documents,
    jobCount: overview.total,
    gmailConnected: gmail.data.connected,
  });
  const done = steps.filter((step) => step.done).length;
  if (done === steps.length) return null;
  const ICONS: Record<string, TablerIcon> = {
    cv: IconFileText,
    job: IconSearch,
    gmail: IconBrandGmail,
  };
  return (
    <section
      className={classes.setup}
      aria-labelledby="first-steps"
      data-testid="overview-first-steps"
      data-compact={compact || undefined}
    >
      <div className={classes.panelHead}>
        <h2 className={classes.panelTitle} id="first-steps">
          {compact ? "Finish setting up" : "Get started in three steps"}
        </h2>
        <span className={classes.setupProgress}>
          {done} of {steps.length} done
        </span>
      </div>
      <Progress
        value={(done / steps.length) * 100}
        size="sm"
        aria-label={`Setup: ${done} of ${steps.length} steps done`}
      />
      <ol className={classes.steps}>
        {steps.map((step) => (
          <li key={step.id} className={classes.step} data-done={step.done || undefined}>
            <span className={classes.stepIcon} aria-hidden="true">
              <Icon icon={step.done ? IconCheck : (ICONS[step.id] ?? IconCircleDashed)} size={20} />
            </span>
            <span className={classes.rowText}>
              <span className={classes.rowTitle}>
                {step.label}
                {step.done ? <VisuallyHidden> (done)</VisuallyHidden> : null}
              </span>
              {!compact ? <span className={classes.rowMeta}>{step.description}</span> : null}
            </span>
            {step.done ? (
              <span className={classes.stepDone}>Done</span>
            ) : (
              <LinkButton href={step.href} size="xs" variant="default">
                {step.action}
              </LinkButton>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function OverviewView() {
  const queryClient = useQueryClient();
  const [now] = useState(() => new Date());
  const [notice, setNotice] = useState<string | null>(null);
  const overview = useQuery<Overview, ApiError>({
    queryKey: overviewKeys.counts,
    queryFn: ({ signal }) => fetchOverview(signal),
  });
  const activity = useQuery<ActivityItem[], ApiError>({
    queryKey: overviewKeys.activity,
    queryFn: ({ signal }) => fetchActivity(60, signal),
  });
  const undo = useMutation<unknown, ApiError, ActivityItem>({
    mutationFn: (item) => undoMove(item.job?.id ?? 0, item.event_id ?? 0),
    onSuccess: async (_result, item) => {
      setNotice(
        `Undone: ${item.job?.title ?? "the card"} is back at ${boardStageStyles[stageOf(item.from_status)].label}.`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: overviewKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["jobs"] }),
      ]);
    },
  });

  const items = useMemo(() => activity.data ?? [], [activity.data]);
  const attention = needsAttention(items);
  const interviews = upcomingInterviews(items, now);
  const actions = nextActions(items, now).slice(0, 6);
  const changes = recentChanges(items);
  const data = overview.data;
  const newAccount = data !== undefined && data.total === 0;
  // Two columns from 1200 px (the CSS breakpoint of .grid). Narrower, the panels are one
  // column in DOM order, so reading and Tab order match what is seen.
  const wide = useMatchMedia("(min-width: 75em)", true);

  const attentionPanel = (
    <Section id="attention" title="Needs your attention" count={attention.length}>
      {attention.length ? (
        <ul className={classes.list}>
          {attention.map((item) => (
            <AttentionRow key={item.id} item={item} now={now} />
          ))}
        </ul>
      ) : (
        <Empty>Nothing waits for you. Emails to review and steps to approve show here.</Empty>
      )}
    </Section>
  );
  const recentPanel = (
    <Section
      id="recent"
      title="Recent changes"
      action={
        <Link href="/board" className={classes.more}>
          All applications
        </Link>
      }
    >
      {changes.length ? (
        <ul className={`${classes.list} ${classes.changes}`}>
          {changes.map((item) => (
            <ChangeRow
              key={item.id}
              item={item}
              now={now}
              onUndo={(picked) => undo.mutate(picked)}
              undoing={undo.isPending && undo.variables?.id === item.id}
            />
          ))}
        </ul>
      ) : (
        <Empty>No card has moved yet.</Empty>
      )}
    </Section>
  );
  const interviewsPanel = (
    <Section
      id="interviews"
      title="Upcoming interviews"
      count={interviews.length}
      action={
        <Link href="/interview" className={classes.more}>
          Interview prep
        </Link>
      }
    >
      {interviews.length ? (
        <ul className={classes.list}>
          {interviews.map((item) => (
            <DueRow key={item.id} item={item} now={now} interview />
          ))}
        </ul>
      ) : (
        <Empty>No interview in the next 7 days.</Empty>
      )}
    </Section>
  );
  const actionsPanel = (
    <Section id="next-actions" title="Next actions" count={data?.next_actions_due}>
      {actions.length ? (
        <ul className={classes.list}>
          {actions.map((item) => (
            <DueRow key={item.id} item={item} now={now} />
          ))}
        </ul>
      ) : (
        <Empty>No next action planned. Add one in an application&apos;s details.</Empty>
      )}
    </Section>
  );
  const savedPanel = data?.saved_searches.length ? (
    <Section id="saved-searches" title="Saved searches">
      <ul className={classes.list}>
        {data.saved_searches.map((search) => (
          <li key={search.id}>
            <Link href={`/jobs?search=${search.id}`} className={classes.row}>
              <span className={classes.rowIcon} data-tone="blue">
                <Icon icon={IconSearch} size={20} />
              </span>
              <span className={classes.rowText}>
                <span className={classes.rowTitle}>
                  <UntrustedText as="span" text={search.name} preserveLineBreaks={false} />
                </span>
                <span className={classes.rowMeta}>
                  {search.total} results
                  {search.new_count > 0 ? ` · ${search.new_count} new in the latest run` : ""}
                </span>
              </span>
              <Icon icon={IconChevronRight} size={16} className={classes.chevron} />
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  ) : null;

  return (
    <div className={classes.page} data-testid="overview-page">
      <PageHeader
        title="Overview"
        description="What needs your attention today."
        action={<LinkButton href="/jobs">Find jobs</LinkButton>}
        secondaryActions={
          <LinkButton href="/board" variant="default">
            Applications
          </LinkButton>
        }
      />
      <ErrorAlert
        error={overview.error ?? activity.error}
        title="Couldn't load the overview"
        onRetry={() => {
          void overview.refetch();
          void activity.refetch();
        }}
      />
      <div role="status" aria-live="polite" className={classes.notice}>
        {notice ? (
          <p className={classes.noticeText}>
            <Icon icon={IconCheck} size={16} /> {notice}
          </p>
        ) : null}
      </div>
      <ErrorAlert error={undo.error} title="Couldn't undo the move" />

      {data ? (
        <>
          <FirstSteps overview={data} compact={!newAccount} />
          {!newAccount ? <StageTiles overview={data} /> : null}
          {newAccount && data.new_jobs_today > 0 ? (
            // No board yet, but a daily search found jobs: that tile alone.
            <div className={classes.tiles}>
              <NewJobsTile overview={data} />
            </div>
          ) : null}
        </>
      ) : null}

      {data && !newAccount ? (
        wide ? (
          <div className={classes.grid}>
            <div className={classes.column}>
              {attentionPanel}
              {recentPanel}
            </div>
            <div className={classes.column}>
              {interviewsPanel}
              {actionsPanel}
              {savedPanel}
            </div>
          </div>
        ) : (
          // One column: what to do comes before what happened.
          <div className={classes.column}>
            {attentionPanel}
            {interviewsPanel}
            {actionsPanel}
            {recentPanel}
            {savedPanel}
          </div>
        )
      ) : null}
    </div>
  );
}
