// What: the job workspace (/board/<jobId>) — the application journey for one job: posting →
//       fit review with evidence → claim review → tailored draft → approval → export.
// Why: the page is drawn ENTIRELY from one snapshot (`GET /jobs/{id}/workflow`), which the
//      server reads from saved state without calling a model. So a browser refresh, a new tab
//      or a server restart shows the same stage, the same drafts and the same run — and never
//      starts (or pays for) anything again. A run starts only on a click.
//        - While a run works, its steps are shown live; when it ends, the snapshot is read
//          again.
//        - When the stage changes, focus moves to the heading of the new section and the
//          change is announced to screen readers.
//        - A failure shows which step failed, what is saved, and the recovery beside it.
// Used by: src/app/(app)/board/[jobId]/page.tsx.

"use client";

import { Button, Skeleton, Tabs } from "@mantine/core";
import { IconArrowLeft, IconMapPin, IconMicrophone } from "@tabler/icons-react";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  CompanyLogo,
  EmptyState,
  ErrorAlert,
  ExternalLink,
  Icon,
  LinkButton,
  PageHeader,
  RunProgress,
  StatusBadge,
  UntrustedText,
} from "@/components";
import { useTrackedRun } from "@/hooks";
import {
  isBoardStage,
  workflowStateForStage,
  type BoardStage,
  type WorkflowState,
} from "@/theme/status";

import { whereLabel } from "../board/board-model";

import { runSubjects, useJobQuery, useRefreshJob, useWorkflowQuery } from "./api";
import { ClaimReview } from "./ClaimReview";
import { DraftPanel } from "./DraftPanel";
import { FailurePanel } from "./FailurePanel";
import { FitReview } from "./FitReview";
import { JourneyStepper } from "./JourneyStepper";
import {
  currentStep,
  journeySteps,
  nextHint,
  runTitle,
  sectionOf,
  STAGE_ANNOUNCEMENTS,
  stoppedAtFit,
  type RecoveryAction,
  type StepKey,
} from "./model";
import { Notice, RequestError } from "./parts";
import { PostingSection } from "./PostingSection";
import { CompanyPanel, DetailsPanel, HistoryPanel, SalaryPanel } from "./SidePanels";
import { NO_ACTIONS, type JobDetail, type Snapshot, type Stage, type StepResult } from "./types";
import { useRunSettled, useWorkflowActions } from "./useWorkflowActions";
import { CompanyDomainEditor } from "./CompanyDomainEditor";
import classes from "./workspace.module.css";

export interface WorkspaceViewProps {
  jobId: number;
}

type SectionKey = Exclude<StepKey, "approved">;

const TABS = [
  { value: "application", label: "Application" },
  { value: "company", label: "Company" },
  { value: "salary", label: "Salary" },
  { value: "details", label: "Details & notes" },
  { value: "history", label: "History" },
] as const;

function WorkspaceSkeleton() {
  return (
    <div className={classes.stack} role="status" aria-label="Loading the job">
      <Skeleton height={34} width="60%" />
      <Skeleton height={18} width="40%" />
      <Skeleton height={48} />
      <Skeleton height={220} />
    </div>
  );
}

function workflowBadge(snapshot: Snapshot, running: boolean): WorkflowState | null {
  if (running) return "running";
  if (snapshot.stage === "finished") {
    if (stoppedAtFit(snapshot)) return null;
    return snapshot.approval?.status === "approved" ? "done" : "needs_review";
  }
  return workflowStateForStage(snapshot.stage);
}

interface WorkspaceProps {
  jobId: number;
  snapshot: Snapshot;
  job: JobDetail | undefined;
}

function Workspace({ jobId, snapshot, job }: WorkspaceProps) {
  const refresh = useRefreshJob(jobId);
  const can = snapshot.can ?? NO_ACTIONS;

  // The run on this job: one just started here, else the one the server reports. Passing the
  // server's run is what makes a reload show the work in progress instead of starting again.
  const tracked = useTrackedRun<StepResult>(runSubjects.workflow(jobId), {
    initialRun: snapshot.latest_run,
    onFinished: refresh,
  });
  const serverRun = snapshot.latest_run;
  useRunSettled(
    tracked.run,
    serverRun?.id === tracked.run?.id && serverRun?.status === tracked.run?.status,
    refresh,
  );
  const actions = useWorkflowActions(jobId, tracked.track);
  const running = tracked.isActive;

  // Which section is open: the current step, unless the user opened another one. The choice
  // is remembered per stage, so it resets by itself when the workflow moves on.
  const [choice, setChoice] = useState<{ stage: Stage; section: SectionKey } | null>(null);
  const current = sectionOf(currentStep(snapshot));
  const section = choice !== null && choice.stage === snapshot.stage ? choice.section : current;
  const steps = useMemo(() => journeySteps(snapshot), [snapshot]);

  // When the stage changes: focus the new section's heading and announce it.
  const headingRef = useRef<HTMLHeadingElement>(null);
  const liveRef = useRef<HTMLParagraphElement>(null);
  const seen = useRef<{ stage: Stage; revision: string | null } | null>(null);
  const revisionId = snapshot.current_draft?.revision_id ?? null;
  const revisionVersion = snapshot.current_draft?.version ?? null;
  useEffect(() => {
    const before = seen.current;
    seen.current = { stage: snapshot.stage, revision: revisionId };
    if (before === null) return; // first paint: the reader starts at the top of the page
    const live = liveRef.current;
    if (before.stage !== snapshot.stage) {
      headingRef.current?.focus();
      if (live) live.textContent = STAGE_ANNOUNCEMENTS[snapshot.stage];
    } else if (before.revision !== revisionId && revisionVersion !== null && live) {
      live.textContent = `Revision ${revisionVersion} is now the newest revision.`;
    }
  }, [snapshot.stage, revisionId, revisionVersion]);

  const recover = (kind: RecoveryAction["kind"]): void => {
    if (kind === "retry") actions.retry.start();
    else actions.start.start({ restart: true });
  };

  const boardStage: BoardStage = isBoardStage(snapshot.status) ? snapshot.status : "saved";
  const badge = workflowBadge(snapshot, running);
  const company = job?.company_known === false ? "Company not named" : snapshot.company;
  // "Berlin · Hybrid" as on the board card; the posting's place until the job is loaded.
  const location = (job ? whereLabel(job) : null) ?? snapshot.posting?.location;
  const failure = running ? null : (snapshot.last_failure ?? null);
  const interruptedWithoutFailure = !running && failure === null && can.retry;

  return (
    <>
      <PageHeader
        title={snapshot.title}
        breadcrumbs={[{ label: "Applications", href: "/board" }, { label: snapshot.title }]}
        description={
          <span className={classes.employer}>
            <CompanyLogo
              name={job?.company_known === false ? null : snapshot.company}
              domain={job?.company_domain}
              size={48}
            />
            <span className={classes.employerText}>
              <span className={classes.metaLine}>
                <span className={classes.metaItem}>
                  <UntrustedText as="span" text={company} preserveLineBreaks={false} />
                </span>
                {location ? (
                  <span className={classes.metaItem}>
                    <Icon icon={IconMapPin} size={16} />
                    <UntrustedText as="span" text={location} preserveLineBreaks={false} />
                  </span>
                ) : null}
                {job?.url ? <ExternalLink href={job.url}>Original posting</ExternalLink> : null}
              </span>
              {job ? <CompanyDomainEditor jobId={jobId} job={job} /> : null}
            </span>
          </span>
        }
        meta={
          <>
            <StatusBadge kind="stage" value={boardStage} />
            {badge ? <StatusBadge kind="workflow" value={badge} /> : null}
          </>
        }
        secondaryActions={
          <>
            <LinkButton
              href="/board"
              variant="subtle"
              leftSection={<IconArrowLeft size={16} aria-hidden="true" />}
            >
              Back to board
            </LinkButton>
            <LinkButton
              href={`/board/${jobId}/interview`}
              variant="default"
              leftSection={<IconMicrophone size={16} aria-hidden="true" />}
            >
              Interview practice
            </LinkButton>
          </>
        }
      />

      <Tabs defaultValue="application" keepMounted={false}>
        <Tabs.List aria-label="Parts of this job">
          {TABS.map((tab) => (
            <Tabs.Tab key={tab.value} value={tab.value}>
              {tab.label}
            </Tabs.Tab>
          ))}
        </Tabs.List>

        <Tabs.Panel value="application" className={classes.tabPanel}>
          <div className={classes.stack} data-testid="workspace" data-stage={snapshot.stage}>
            <JourneyStepper
              steps={steps}
              shown={section}
              onSelect={(step) => setChoice({ stage: snapshot.stage, section: sectionOf(step) })}
              hint={nextHint(snapshot, running)}
            />
            <p ref={liveRef} className={classes.live} role="status" aria-live="polite" />

            {running ? (
              <RunProgress
                run={tracked.run}
                title={runTitle(tracked.run?.kind)}
                pollError={tracked.pollError}
              />
            ) : null}

            {failure ? (
              <FailurePanel
                failure={failure}
                can={can}
                onRecover={recover}
                recovering={actions.retry.isStarting || actions.start.isStarting}
                error={actions.retry.error}
              />
            ) : null}

            {interruptedWithoutFailure ? (
              <Notice tone="orange" title="The last step didn't finish" testId="interrupted-notice">
                <p>
                  Finished steps are saved. Resuming continues from the last saved step; nothing
                  runs twice.
                </p>
                <Button
                  variant="default"
                  size="xs"
                  onClick={() => actions.retry.start()}
                  loading={actions.retry.isStarting}
                >
                  Resume
                </Button>
                <RequestError error={actions.retry.error} title="Couldn't resume" />
              </Notice>
            ) : null}

            {stoppedAtFit(snapshot) && section !== "fit" ? (
              <Notice tone="neutral">
                <p>You stopped this application at the fit review: no drafts were written.</p>
              </Notice>
            ) : null}

            {section === "posting" ? (
              <PostingSection
                snapshot={snapshot}
                job={job}
                headingRef={headingRef}
                busy={running}
                onStart={(restart) => actions.start.start({ restart })}
                starting={actions.start.isStarting}
                startError={actions.start.error}
              />
            ) : null}

            {section === "fit" && snapshot.fit ? (
              <FitReview
                fit={snapshot.fit}
                warnings={snapshot.warnings}
                headingRef={headingRef}
                pending={can.fit_review}
                instructions={
                  snapshot.pending?.kind === "fit_review"
                    ? snapshot.pending.instructions
                    : undefined
                }
                reviewAction={snapshot.review_action}
                busy={running}
                onDecide={actions.fitReview.start}
                deciding={actions.fitReview.isStarting}
                error={can.fit_review ? actions.fitReview.error : null}
              />
            ) : null}

            {section === "claims" ? (
              <ClaimReview
                jobId={jobId}
                claims={snapshot.claims ?? []}
                headingRef={headingRef}
                pending={can.claim_review}
                instructions={
                  snapshot.pending?.kind === "claim_check"
                    ? snapshot.pending.instructions
                    : undefined
                }
                newFacts={snapshot.new_facts}
                busy={running}
                onSubmit={actions.claimReview.start}
                submitting={actions.claimReview.isStarting}
                error={can.claim_review ? actions.claimReview.error : null}
              />
            ) : null}

            {section === "draft" && snapshot.current_draft ? (
              <DraftPanel
                jobId={jobId}
                snapshot={snapshot}
                jobStatus={snapshot.status}
                headingRef={headingRef}
                busy={running}
                onDraftReview={actions.draftReview.start}
                reviewing={actions.draftReview.isStarting}
                reviewError={can.draft_review ? actions.draftReview.error : null}
              />
            ) : null}
          </div>
        </Tabs.Panel>

        <Tabs.Panel value="company" className={classes.tabPanel}>
          <CompanyPanel jobId={jobId} />
        </Tabs.Panel>
        <Tabs.Panel value="salary" className={classes.tabPanel}>
          <SalaryPanel jobId={jobId} />
        </Tabs.Panel>
        <Tabs.Panel value="details" className={classes.tabPanel}>
          <DetailsPanel jobId={jobId} job={job} />
        </Tabs.Panel>
        <Tabs.Panel value="history" className={classes.tabPanel}>
          <HistoryPanel jobId={jobId} />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

export function WorkspaceView({ jobId }: WorkspaceViewProps) {
  const workflow = useWorkflowQuery(jobId);
  const job = useJobQuery(jobId);

  if (workflow.isPending) return <WorkspaceSkeleton />;
  if (workflow.isError) {
    if (workflow.error.isNotFound) {
      return (
        <>
          <PageHeader
            title="Job not found"
            breadcrumbs={[{ label: "Applications", href: "/board" }, { label: "Job not found" }]}
          />
          <EmptyState
            title="This job doesn't exist"
            description="It may have been deleted, or the link is wrong. Your other jobs are on the board."
            action={<LinkButton href="/board">Back to board</LinkButton>}
          />
        </>
      );
    }
    return (
      <>
        <PageHeader
          title="Job"
          breadcrumbs={[{ label: "Applications", href: "/board" }, { label: "Job" }]}
        />
        <ErrorAlert
          error={workflow.error}
          title="Couldn't load this job"
          onRetry={() => void workflow.refetch()}
          retrying={workflow.isFetching}
        />
      </>
    );
  }
  return <Workspace jobId={jobId} snapshot={workflow.data} job={job.data} />;
}
