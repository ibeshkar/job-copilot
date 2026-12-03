// What: the secondary tabs of the job workspace — company research, salary estimate, job
//       details with notes, and the card's history.
// Why: they support the application but are not steps of it. Company research and the salary
//      estimate search the web and call a model, so each is a run the user starts on purpose;
//      a saved result is shown again without asking twice. Everything that came from the web
//      or the posting is rendered as plain text, and every outside link is an <ExternalLink>
//      the user clicks themselves.
// Used by: WorkspaceView.

"use client";

import { Button, NativeSelect, Textarea, TextInput } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { IconTarget } from "@tabler/icons-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  ConfirmDialog,
  EmptyState,
  ErrorAlert,
  ExternalLink,
  RunProgress,
  StatusBadge,
  UntrustedText,
} from "@/components";
import { useAuthStatus, useStartRun, useTrackedRun } from "@/hooks";
import { api, toApiError, unwrap, type ApiError, type Schemas } from "@/lib/api";
import { BOARD_STAGES, boardStageStyles, isBoardStage, type BoardStage } from "@/theme/status";

import {
  call,
  invalidateJob,
  runSubjects,
  useCompanyQuery,
  useHistoryQuery,
  useSalaryQuery,
  workspaceKeys,
} from "./api";
import { formatDateTime, formatMoney } from "./model";
import { Notice, RequestError, Section, ToneBadge } from "./parts";
import type { BoardEvent, JobDetail, SalaryState } from "./types";
import { useRunSettled } from "./useWorkflowActions";
import classes from "./workspace.module.css";

function Loading({ what }: { what: string }) {
  return (
    <p className={classes.muted} role="status">
      Loading {what}…
    </p>
  );
}

function TextList({ title, items }: { title: string; items: readonly string[] }) {
  if (items.length === 0) return null;
  return (
    <div className={classes.cardStack}>
      <h3 className={classes.subheading}>{title}</h3>
      <ul className={classes.bulletList}>
        {items.map((item) => (
          <li key={item}>
            <UntrustedText as="span" text={item} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function OriginBadge() {
  const status = useAuthStatus();
  if (status.data === undefined) return null;
  return <StatusBadge kind="origin" value={status.data.offline_mode ? "fixture" : "live"} />;
}

function WebResults({
  title,
  results,
  showContent,
}: {
  title: string;
  results: readonly Schemas["WebResultOut"][];
  showContent: boolean;
}) {
  if (results.length === 0) return null;
  return (
    <div className={classes.cardStack}>
      <h3 className={classes.subheading}>{title}</h3>
      <ul className={classes.plainList}>
        {results.map((result) => (
          <li key={result.url} className={classes.cardStack}>
            <span>
              <ExternalLink href={result.url} showHost>
                <UntrustedText
                  as="span"
                  text={result.title}
                  preserveLineBreaks={false}
                  fallback="Untitled page"
                />
              </ExternalLink>
              {result.published ? (
                <span className={classes.muted}> · {result.published}</span>
              ) : null}
            </span>
            {showContent ? (
              <UntrustedText text={result.content} lineClamp={3} className={classes.muted} />
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- company research

export function CompanyPanel({ jobId }: { jobId: number }) {
  const queryClient = useQueryClient();
  const company = useCompanyQuery(jobId);
  const [focus, setFocus] = useState("");
  const tracked = useTrackedRun(runSubjects.company(jobId), {
    initialRun: company.data?.latest_run,
  });
  const serverRun = company.data?.latest_run;
  useRunSettled(
    tracked.run,
    serverRun?.id === tracked.run?.id && serverRun?.status === tracked.run?.status,
    () => void queryClient.invalidateQueries({ queryKey: workspaceKeys.company(jobId) }),
  );
  const starter = useStartRun<string>({
    start: async (text, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/company/research", {
          params: { path: { job_id: jobId }, header: context.headers },
          body: { focus: text.trim() || null },
        }),
      ),
    onStarted: tracked.track,
  });

  if (company.isPending) return <Loading what="the company research" />;
  if (company.isError) {
    return (
      <ErrorAlert
        error={company.error}
        title="Couldn't load the company research"
        onRetry={() => void company.refetch()}
        retrying={company.isFetching}
      />
    );
  }
  const { research, available, company_known: known } = company.data;
  const canRun = available && known && !tracked.isActive;

  return (
    <Section
      id="company-heading"
      title="Company research"
      meta={research ? <OriginBadge /> : null}
      intro="A short brief about the employer from a web search: what they do, what they build with, and honest things to mention. It is saved, so you only pay for it once."
    >
      {!available ? (
        <Notice tone="neutral" title="Web search isn't set up on this server">
          <p>Company research needs it. Ask whoever runs this server to add a web search key.</p>
        </Notice>
      ) : null}
      {available && !known ? (
        <Notice tone="amber" title="The posting doesn't name the company">
          <p>Add the company name under “Details &amp; notes”, then research it here.</p>
        </Notice>
      ) : null}

      <div className={classes.form}>
        <TextInput
          label="Focus (optional)"
          description="Something you want to know in particular, e.g. “engineering culture”."
          value={focus}
          onChange={(event) => setFocus(event.currentTarget.value)}
          error={starter.error?.fields.focus}
          disabled={!canRun}
        />
        <div className={classes.actions}>
          <Button
            variant={research ? "default" : "filled"}
            onClick={() => starter.start(focus)}
            loading={starter.isStarting}
            disabled={!canRun}
          >
            {research ? "Research again" : "Research this company"}
          </Button>
        </div>
      </div>
      <RequestError error={starter.error} title="Couldn't start the research" hideFields />
      <RunProgress
        run={tracked.run}
        title="Researching the company"
        headingLevel={3}
        pollError={tracked.pollError}
        onRetry={() => starter.start(focus)}
        retrying={starter.isStarting}
        hideWhenSucceeded
      />

      {research ? (
        <div className={`${classes.card} ${classes.cardStack}`} data-testid="company-research">
          <p className={classes.muted}>
            <UntrustedText as="span" text={research.company} preserveLineBreaks={false} /> ·
            researched {formatDateTime(research.researched_at)}
            {research.focus ? ` · focus: ${research.focus}` : ""}
          </p>
          <UntrustedText text={research.brief.summary} className={classes.text} />
          <TextList title="Products and services" items={research.brief.products} />
          <TextList title="Technology" items={research.brief.tech_stack} />
          <TextList title="Culture" items={research.brief.culture} />
          <TextList title="Honest things to mention" items={research.brief.talking_points} />
          {research.news === null || research.news === undefined ? (
            <p className={classes.muted}>Research again to load recent news.</p>
          ) : research.news.length === 0 ? (
            <p className={classes.muted}>No news from the last 12 months was found.</p>
          ) : (
            <WebResults title="Recent news" results={research.news} showContent />
          )}
          <WebResults title="Sources" results={research.sources} showContent={false} />
          <p className={classes.muted}>
            The brief is written by an AI from these pages. Check anything you plan to rely on at
            the source.
          </p>
        </div>
      ) : tracked.isActive ? null : (
        <EmptyState
          headingLevel={3}
          title="No research yet"
          description="Start it when you want to tailor your letter to the employer or prepare for an interview."
        />
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- salary estimate

const POSITION_TEXT: Record<Schemas["SalaryEstimate"]["expectation_position"], string> = {
  below: "Your expected salary is below the estimated range.",
  within: "Your expected salary is within the estimated range.",
  above: "Your expected salary is above the estimated range.",
  unknown: "",
};

/** How the range is computed (app/tools/salary.py: salary_range, build_estimate, drop_outliers). */
export const SALARY_METHOD =
  "The range runs from the 25th to the 75th percentile of the figures found, converted to yearly gross EUR and rounded to €500; the typical value is the median. When at least two figures are for this role and place, only those are used, otherwise all usable figures. Figures far outside the others are left out as outliers.";

export const ENTGELTATLAS_URL = "https://web.arbeitsagentur.de/entgeltatlas/";

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

function SalarySources({
  title,
  sources,
  dropped,
}: {
  title: string;
  sources: NonNullable<SalaryState["used_sources"]>;
  dropped: boolean;
}) {
  if (sources.length === 0) return null;
  return (
    <div className={classes.cardStack}>
      <h3 className={classes.subheading}>{title}</h3>
      <ul className={classes.plainList}>
        {sources.map((source, index) => (
          <li
            key={`${source.point.source_url}:${index}`}
            data-testid={dropped ? "salary-source-dropped" : "salary-source"}
            data-relevant={source.relevant ? "true" : undefined}
          >
            <ExternalLink href={source.point.source_url} showHost>
              <UntrustedText
                as="span"
                text={source.source_title}
                preserveLineBreaks={false}
                fallback="Source"
              />
            </ExternalLink>
            {!dropped && source.relevant ? (
              <>
                {" "}
                <ToneBadge
                  tone="green"
                  value="relevant"
                  icon={<IconTarget size={12} aria-hidden="true" />}
                >
                  Same role and place
                </ToneBadge>
              </>
            ) : null}
            <span className={classes.muted}>
              {" "}
              ·{" "}
              <UntrustedText
                as="span"
                text={source.point.role}
                preserveLineBreaks={false}
                fallback="role not stated"
              />
              ,{" "}
              <UntrustedText
                as="span"
                text={source.point.location}
                preserveLineBreaks={false}
                fallback="place not stated"
              />
            </span>
            <span className={classes.muted} data-numeric>
              {" "}
              · {formatMoney(source.point.amount, source.point.currency)} {source.point.period},{" "}
              {source.point.basis}
              {source.yearly_gross ? ` → ${formatMoney(source.yearly_gross, "EUR")} a year` : ""}
              {dropped && source.dropped_reason ? ` · not used: ${source.dropped_reason}` : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function SalaryQueries({ queries }: { queries: readonly string[] }) {
  if (queries.length === 0) return null;
  return (
    <p className={classes.muted} data-testid="salary-queries">
      Searched for:{" "}
      {queries.map((query, index) => (
        <span key={`${query}:${index}`}>
          {index > 0 ? " · " : ""}“
          <UntrustedText as="span" text={query} preserveLineBreaks={false} />”
        </span>
      ))}
    </p>
  );
}

/** Where the figures came from: the ones used, the ones left out, and the searches. */
function SalaryEvidence({
  used,
  dropped,
  queries,
}: {
  used: NonNullable<SalaryState["used_sources"]>;
  dropped: NonNullable<SalaryState["dropped_sources"]>;
  queries: readonly string[];
}) {
  return (
    <>
      <SalarySources title="Figures the range is built from" sources={used} dropped={false} />
      <SalarySources title="Figures that were left out" sources={dropped} dropped />
      <SalaryQueries queries={queries} />
    </>
  );
}

export function SalaryPanel({ jobId }: { jobId: number }) {
  const queryClient = useQueryClient();
  const salary = useSalaryQuery(jobId);
  const tracked = useTrackedRun(runSubjects.salary(jobId), {
    initialRun: salary.data?.latest_run,
  });
  const serverRun = salary.data?.latest_run;
  useRunSettled(
    tracked.run,
    serverRun?.id === tracked.run?.id && serverRun?.status === tracked.run?.status,
    () => void invalidateJob(queryClient, jobId),
  );
  const starter = useStartRun<void>({
    start: async (_variables, context) =>
      unwrap(
        await api.POST("/api/v1/jobs/{job_id}/salary/estimate", {
          params: { path: { job_id: jobId }, header: context.headers },
        }),
      ),
    onStarted: tracked.track,
  });

  if (salary.isPending) return <Loading what="the salary estimate" />;
  if (salary.isError) {
    return (
      <ErrorAlert
        error={salary.error}
        title="Couldn't load the salary estimate"
        onRetry={() => void salary.refetch()}
        retrying={salary.isFetching}
      />
    );
  }
  const { estimate, available, disclaimer } = salary.data;
  const used = salary.data.used_sources ?? [];
  const dropped = salary.data.dropped_sources ?? [];
  const canRun = available && !tracked.isActive;
  const usable = (estimate?.data_points ?? []).filter((point) => !point.dropped_reason);
  const usableCount = usable.length;
  const relevantCount = usable.filter((point) => point.relevant && !point.from_posting).length;

  return (
    <Section
      id="salary-heading"
      title="Salary estimate"
      meta={estimate ? <OriginBadge /> : null}
      intro="A range for this role from salary figures found on the web, with the sources and how sure the estimate is."
    >
      {!available ? (
        <Notice tone="neutral" title="Web search isn't set up on this server">
          <p>The salary estimate needs it.</p>
        </Notice>
      ) : null}
      <div className={classes.actions}>
        <Button
          variant={estimate ? "default" : "filled"}
          onClick={() => starter.start()}
          loading={starter.isStarting}
          disabled={!canRun}
        >
          {estimate ? "Refresh the estimate" : "Estimate the salary"}
        </Button>
      </div>
      <RequestError error={starter.error} title="Couldn't start the estimate" />
      <RunProgress
        run={tracked.run}
        title="Estimating the salary"
        headingLevel={3}
        pollError={tracked.pollError}
        onRetry={() => starter.start()}
        retrying={starter.isStarting}
        hideWhenSucceeded
      />

      {estimate && estimate.status === "not_enough_data" ? (
        <div
          className={classes.cardStack}
          data-testid="salary-estimate"
          data-status="not_enough_data"
        >
          <Notice tone="amber" title="Not enough data for an estimate">
            <p data-testid="salary-not-enough">
              I found {plural(used.length, "usable salary figure", "usable salary figures")} and{" "}
              {estimate.posting_salary ? (
                <>
                  the posting&apos;s salary (“
                  <UntrustedText
                    as="span"
                    text={estimate.posting_salary}
                    preserveLineBreaks={false}
                  />
                  ”) couldn&apos;t be read
                </>
              ) : (
                "the posting doesn't state a salary"
              )}
              , so no range is shown rather than a guess.
            </p>
            <p>
              Try “Refresh the estimate” later, check the{" "}
              <ExternalLink href={ENTGELTATLAS_URL}>Entgeltatlas</ExternalLink> of the Federal
              Employment Agency, or ask the recruiter for the salary band.
            </p>
          </Notice>
          {used.length + dropped.length > 0 || (estimate.queries ?? []).length > 0 ? (
            <div className={`${classes.card} ${classes.cardStack}`}>
              <SalaryEvidence used={used} dropped={dropped} queries={estimate.queries ?? []} />
            </div>
          ) : null}
          <p className={classes.muted}>
            Checked {formatDateTime(estimate.estimated_at)}. {disclaimer}
          </p>
        </div>
      ) : null}

      {estimate && estimate.status === "ok" ? (
        <div className={`${classes.card} ${classes.cardStack}`} data-testid="salary-estimate">
          <p className={classes.range} data-numeric>
            {formatMoney(estimate.low, estimate.currency)} –{" "}
            {formatMoney(estimate.high, estimate.currency)}
          </p>
          <dl className={classes.keyValue}>
            <dt>Typical</dt>
            <dd data-numeric>{formatMoney(estimate.typical, estimate.currency)} a year, gross</dd>
            <dt>Confidence</dt>
            <dd>{estimate.confidence ?? "not stated"}</dd>
            <dt>Data points</dt>
            <dd data-numeric data-testid="salary-data-points">
              {plural(usableCount, "usable figure", "usable figures")}
              {relevantCount > 0 ? `, ${relevantCount} for this role and place` : ""}
            </dd>
            {estimate.posting_salary ? (
              <>
                <dt>In the posting</dt>
                <dd>
                  <UntrustedText as="span" text={estimate.posting_salary} />
                </dd>
              </>
            ) : null}
            {estimate.expectation ? (
              <>
                <dt>Your expectation</dt>
                <dd>{estimate.expectation}</dd>
              </>
            ) : null}
            <dt>Estimated</dt>
            <dd>{formatDateTime(estimate.estimated_at)}</dd>
          </dl>
          {POSITION_TEXT[estimate.expectation_position] ? (
            <p className={classes.text}>{POSITION_TEXT[estimate.expectation_position]}</p>
          ) : (
            <p className={classes.muted}>
              Add your expected salary under “What I know about you” to see how it compares.
            </p>
          )}
          {estimate.explanation ? (
            <>
              {estimate.explanation.expectation_comparison ? (
                <p className={classes.text}>{estimate.explanation.expectation_comparison}</p>
              ) : null}
              <TextList title="What pushes the range up" items={estimate.explanation.factors_up} />
              <TextList
                title="What pushes the range down"
                items={estimate.explanation.factors_down}
              />
              <TextList title="For the negotiation" items={estimate.explanation.negotiation_tips} />
            </>
          ) : null}
          <SalaryEvidence used={used} dropped={dropped} queries={estimate.queries ?? []} />
          <p className={classes.muted} data-testid="salary-method">
            {SALARY_METHOD}
          </p>
          <p className={classes.muted}>{disclaimer}</p>
        </div>
      ) : null}

      {!estimate && !tracked.isActive ? (
        <EmptyState
          headingLevel={3}
          title="No estimate yet"
          description="Start it to see a range for this role with its sources. The result is saved."
        />
      ) : null}
    </Section>
  );
}

// ---------------------------------------------------------------- job details and notes

interface DetailsFormProps {
  jobId: number;
  job: JobDetail;
}

function DetailsForm({ jobId, job }: DetailsFormProps) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const [title, setTitle] = useState(job.title);
  const [companyName, setCompanyName] = useState(job.company_known ? job.company : "");
  const [notes, setNotes] = useState(job.notes);
  const [nextAction, setNextAction] = useState(job.next_action ?? "");
  const [due, setDue] = useState(job.next_action_date ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const boardStage: BoardStage = isBoardStage(job.status) ? job.status : "saved";

  const save = useMutation<Schemas["JobUpdated"], ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.PATCH("/api/v1/jobs/{job_id}", {
          params: { path: { job_id: jobId } },
          body: {
            title,
            company: companyName,
            notes,
            next_action: nextAction.trim() || null,
            next_action_date: due || null,
          },
        }),
      ),
    onSuccess: () => void invalidateJob(queryClient, jobId),
  });

  const move = useMutation<Schemas["TransitionOut"], ApiError, BoardStage>({
    mutationFn: (status) =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/move", {
          params: { path: { job_id: jobId } },
          body: { status },
        }),
      ),
    onSuccess: () => void invalidateJob(queryClient, jobId),
  });

  const remove = useMutation<void, ApiError, void>({
    mutationFn: async () => {
      try {
        await api.DELETE("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } } });
      } catch (error) {
        throw toApiError(error);
      }
    },
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: workspaceKeys.all(jobId) });
      router.push("/board");
    },
  });

  const fields = save.error?.fields ?? {};
  return (
    <>
      <form
        className={classes.form}
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <TextInput
          label="Job title"
          value={title}
          onChange={(event) => setTitle(event.currentTarget.value)}
          error={fields.title}
        />
        <TextInput
          label="Company"
          value={companyName}
          onChange={(event) => setCompanyName(event.currentTarget.value)}
          error={fields.company}
        />
        <Textarea
          label="Notes"
          description="Only you see them."
          value={notes}
          onChange={(event) => setNotes(event.currentTarget.value)}
          autosize
          minRows={4}
          maxRows={16}
          error={fields.notes}
        />
        <TextInput
          label="Next action"
          value={nextAction}
          onChange={(event) => setNextAction(event.currentTarget.value)}
          error={fields.next_action}
        />
        <TextInput
          type="date"
          label="Due date"
          value={due}
          onChange={(event) => setDue(event.currentTarget.value)}
          error={fields.next_action_date}
        />
        <div className={classes.actions}>
          <Button type="submit" variant="default" loading={save.isPending}>
            Save details
          </Button>
        </div>
        {save.isSuccess ? (
          <Notice
            tone={(save.data.warnings ?? []).length > 0 ? "amber" : "green"}
            role="status"
            testId="details-saved"
          >
            <p>Saved.</p>
            {(save.data.warnings ?? []).map((warning) => (
              <p key={warning}>{warning}</p>
            ))}
          </Notice>
        ) : null}
        <ErrorAlert error={save.error} title="Couldn't save the details" hideFields />
      </form>

      <div className={classes.form}>
        <NativeSelect
          label="Board column"
          description="Moving the card here is recorded in its history and can be undone there."
          value={boardStage}
          onChange={(event) => {
            const next = event.currentTarget.value;
            if (isBoardStage(next) && next !== boardStage) move.mutate(next);
          }}
          data={BOARD_STAGES.map((stage) => ({
            value: stage,
            label: boardStageStyles[stage].label,
          }))}
          disabled={move.isPending}
        />
        <ErrorAlert error={move.error} title="Couldn't move the card" />
      </div>

      <div className={classes.actions}>
        <Button variant="subtle" color="red" onClick={() => setConfirmDelete(true)}>
          Delete this job
        </Button>
      </div>
      <ConfirmDialog
        opened={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        onConfirm={() => remove.mutate()}
        title="Delete this job?"
        confirmLabel="Delete job"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        This removes the job from your board with its fit review, claims, every draft revision, the
        interview practice and the company research. It can&apos;t be undone.
      </ConfirmDialog>
    </>
  );
}

export function DetailsPanel({ jobId, job }: { jobId: number; job: JobDetail | undefined }) {
  return (
    <Section id="details-heading" title="Details & notes">
      {job === undefined ? (
        <Loading what="the job" />
      ) : (
        // Re-created when the saved job changes, so the form shows what is saved.
        <DetailsForm key={job.updated_at ?? "job"} jobId={jobId} job={job} />
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- history

const SOURCE_LABELS: Record<string, string> = {
  manual: "You",
  copilot: "Copilot chat",
  workflow: "Application workflow",
  gmail: "Gmail tracking",
  discovery: "Job search",
};

function stageLabel(status: string): string {
  return isBoardStage(status) ? boardStageStyles[status].label : status;
}

export function HistoryPanel({ jobId }: { jobId: number }) {
  const queryClient = useQueryClient();
  const history = useHistoryQuery(jobId);
  const undo = useMutation<Schemas["TransitionOut"], ApiError, BoardEvent>({
    mutationFn: (event) =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/history/{event_id}/undo", {
          params: { path: { job_id: jobId, event_id: event.id } },
        }),
      ),
    onSuccess: () => void invalidateJob(queryClient, jobId),
  });

  return (
    <Section
      id="history-heading"
      title="History"
      intro="Every move of this card between board columns, newest first."
    >
      {history.isPending ? <Loading what="the history" /> : null}
      <ErrorAlert
        error={history.error}
        title="Couldn't load the history"
        onRetry={() => void history.refetch()}
        retrying={history.isFetching}
      />
      <ErrorAlert error={undo.error} title="Couldn't undo the move" />
      {history.data && history.data.length === 0 ? (
        <EmptyState
          headingLevel={3}
          title="No moves yet"
          description="The card is where it was created. Moves you or the app make appear here with their reason."
        />
      ) : null}
      {history.data && history.data.length > 0 ? (
        <ol className={classes.plainList} aria-label="Card moves, newest first">
          {history.data.map((event) => (
            <li
              key={event.id}
              className={`${classes.card} ${classes.cardStack}`}
              data-undone={event.undone ? "true" : undefined}
            >
              <p className={classes.text}>
                <strong>
                  {stageLabel(event.from_status)} → {stageLabel(event.to_status)}
                </strong>
                {event.undone ? " (undone)" : ""}
              </p>
              <p className={classes.muted}>
                {SOURCE_LABELS[event.source] ?? event.source} · {formatDateTime(event.created_at)}
                {event.reason ? ` · ${event.reason}` : ""}
              </p>
              {event.can_undo ? (
                <div className={classes.actions}>
                  <Button
                    variant="default"
                    size="xs"
                    onClick={() => undo.mutate(event)}
                    loading={undo.isPending}
                    aria-label={`Undo the move to ${stageLabel(event.to_status)}`}
                  >
                    Undo this move
                  </Button>
                </div>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
    </Section>
  );
}
