// What: a card's details beside the board: the posting's key facts, the next step and notes
//       (editable), "I applied", the history of its moves with Undo, and Delete.
// Why: the board answers "where does it stand and why". Every move is listed with who or what
//      made it (you, the copilot, the workflow, job search, Gmail), when and why, and the
//      latest one can be undone. Notes typed but not saved survive a refresh.
// Used by: BoardView.tsx.

"use client";

import {
  Button,
  Drawer,
  Group,
  Skeleton,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  CompanyLogo,
  ConfirmDialog,
  ErrorAlert,
  ExternalLink,
  LinkButton,
  StatusBadge,
} from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { workflowStateForStage } from "@/theme";

import {
  boardKeys,
  deleteJob,
  fetchDrafts,
  fetchHistory,
  fetchJob,
  markApplied,
  updateJob,
  type BoardEvent,
  type DraftRevision,
  type JobCard,
  type JobDetail,
  type JobUpdated,
  type Transition,
} from "./api";
import {
  describeMove,
  employerLabel,
  fitLabel,
  fitTone,
  formatDateTime,
  originHints,
  sourceLabel,
  stageOf,
  whereLabel,
} from "./board-model";
import classes from "./board.module.css";

interface NotesValues {
  next_action: string;
  next_action_date: string;
  notes: string;
}

function notesOf(job: Pick<JobCard, "next_action" | "next_action_date" | "notes">): NotesValues {
  return {
    next_action: job.next_action ?? "",
    next_action_date: job.next_action_date ?? "",
    notes: job.notes ?? "",
  };
}

const UNKNOWN = "unknown";

function fact(value: string | null | undefined): string | null {
  const text = (value ?? "").trim();
  return text && text.toLowerCase() !== UNKNOWN ? text : null;
}

/** What the last save returned. Kept by the drawer: the form remounts with each revision. */
interface SavedNotes {
  revision: string;
  warnings: string[];
}

function NotesForm({
  job,
  saved,
  onSaved,
}: {
  job: JobDetail;
  /** The last save, when this form shows the revision it produced. */
  saved: SavedNotes | null;
  onSaved: (saved: SavedNotes) => void;
}) {
  const user = useUser();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<NotesValues>(notesOf(job));
  const [warnings, setWarnings] = useState<string[]>(saved?.warnings ?? []);
  const [savedOnce, setSavedOnce] = useState(saved !== null);

  const draft = useDraftAutosave<NotesValues>(
    draftKey({
      userId: user.id,
      resource: `job:${job.id}:notes`,
      revision: job.updated_at ?? "0",
    }),
    values,
    { onRestore: (stored) => setValues({ ...notesOf(job), ...stored }) },
  );

  const save = useMutation<JobUpdated, ApiError, NotesValues>({
    mutationFn: (current) =>
      updateJob(job.id, {
        notes: current.notes,
        next_action: current.next_action.trim() || null,
        next_action_date: current.next_action_date || null,
      }),
    onSuccess: async (updated) => {
      draft.clear();
      setWarnings(updated.warnings ?? []);
      setSavedOnce(true);
      setValues(notesOf(updated.job));
      // The new revision remounts this form (see the key in JobDrawer): hand the result over.
      onSaved({ revision: updated.job.updated_at ?? "", warnings: updated.warnings ?? [] });
      queryClient.setQueryData(boardKeys.detail(job.id), updated.job);
      await queryClient.invalidateQueries({ queryKey: boardKeys.board });
    },
  });

  const change = (patch: Partial<NotesValues>): void => {
    setSavedOnce(false);
    setValues((current) => ({ ...current, ...patch }));
  };

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (!save.isPending) save.mutate(values);
  };

  const fieldErrors = save.error?.fields ?? {};

  return (
    <form onSubmit={submit} noValidate aria-label="Next step and notes">
      <Stack gap="sm">
        <TextInput
          label="Next step"
          description="What you want to do next, e.g. “Send the application” or “Follow up with Ms Weber”."
          value={values.next_action}
          onChange={(event) => change({ next_action: event.currentTarget.value })}
          error={fieldErrors.next_action}
          maxLength={200}
        />
        <TextInput
          label="Due date"
          type="date"
          value={values.next_action_date}
          onChange={(event) => change({ next_action_date: event.currentTarget.value })}
          error={fieldErrors.next_action_date}
        />
        <Textarea
          label="Notes"
          description="Only you see them. Contacts, impressions, things to ask."
          value={values.notes}
          onChange={(event) => change({ notes: event.currentTarget.value })}
          error={fieldErrors.notes}
          autosize
          minRows={3}
          maxRows={10}
          maxLength={5000}
        />
        <ErrorAlert
          error={save.error}
          title="The notes were not saved"
          hideFields
          onRetry={() => save.mutate(values)}
          retrying={save.isPending}
        />
        <Group gap="sm" align="center" wrap="wrap">
          <Button type="submit" variant="default" loading={save.isPending}>
            Save notes
          </Button>
          <Text size="sm" role="status" c="dimmed" data-testid="notes-status">
            {savedOnce && !save.isPending
              ? "Saved."
              : draft.hasDraft
                ? "Unsaved changes are kept in this browser."
                : ""}
          </Text>
        </Group>
        {warnings.length > 0 ? (
          <Text size="sm" role="status">
            {warnings.join(" ")}
          </Text>
        ) : null}
      </Stack>
    </form>
  );
}

function AppliedSection({
  job,
  onApplied,
}: {
  job: JobDetail;
  onApplied: (transition: Transition) => void;
}) {
  const drafts = useQuery<DraftRevision[], ApiError>({
    queryKey: boardKeys.drafts(job.id),
    queryFn: ({ signal }) => fetchDrafts(job.id, signal),
  });
  const approved = drafts.data?.find((revision) => revision.approved) ?? null;
  const newest = drafts.data?.reduce<DraftRevision | null>(
    (latest, revision) =>
      latest === null || revision.version > latest.version ? revision : latest,
    null,
  );
  const approvalIsCurrent = approved !== null && newest?.revision_id === approved.revision_id;

  const apply = useMutation<Transition, ApiError, string>({
    mutationFn: (revisionId) => markApplied(job.id, revisionId),
    onSuccess: onApplied,
  });

  return (
    <section className={classes.drawerSection} aria-labelledby="drawer-applied-title">
      <Title order={3} size="h5" id="drawer-applied-title" className={classes.sectionTitle}>
        Applied?
      </Title>
      <ErrorAlert
        error={drafts.error}
        title="Couldn't check the drafts"
        onRetry={() => void drafts.refetch()}
      />
      {drafts.isPending ? <Skeleton height={36} /> : null}
      {drafts.data && approved ? (
        <>
          <Text size="sm">
            {approvalIsCurrent
              ? `You approved cover letter version ${approved.version}. Record that you sent it and the card moves to Applied.`
              : `You approved cover letter version ${approved.version}, but a newer version exists. Approve the newest one on the job's page first.`}
          </Text>
          <div>
            <Button
              variant="default"
              onClick={() => apply.mutate(approved.revision_id)}
              loading={apply.isPending}
            >
              I applied with letter version {approved.version}
            </Button>
          </div>
        </>
      ) : null}
      {drafts.data && !approved ? (
        <Text size="sm">
          This job has no approved cover letter yet. Review and approve one on the job&apos;s page
          to record which letter you sent. If you applied without one, use “Move to…” on the card
          and choose Applied.
        </Text>
      ) : null}
      <ErrorAlert error={apply.error} title="Not marked as applied" />
    </section>
  );
}

function HistorySection({
  jobId,
  onUndo,
  undoingEventId,
  undoError,
}: {
  jobId: number;
  onUndo: (event: BoardEvent) => void;
  undoingEventId: number | null;
  undoError: ApiError | null;
}) {
  const history = useQuery<BoardEvent[], ApiError>({
    queryKey: boardKeys.history(jobId),
    queryFn: ({ signal }) => fetchHistory(jobId, signal),
  });
  return (
    <section className={classes.drawerSection} aria-labelledby="drawer-history-title">
      <Title order={3} size="h5" id="drawer-history-title" className={classes.sectionTitle}>
        History
      </Title>
      <ErrorAlert
        error={history.error}
        title="Couldn't load the history"
        onRetry={() => void history.refetch()}
        retrying={history.isFetching}
      />
      {history.isPending ? <Skeleton height={48} /> : null}
      {history.data && history.data.length === 0 ? (
        <Text size="sm" c="dimmed">
          This card has not been moved yet. Every move will be listed here with who made it and why.
        </Text>
      ) : null}
      {history.data && history.data.length > 0 ? (
        <ol className={classes.history} aria-label="Moves of this card, newest first">
          {history.data.map((event) => (
            <li
              key={event.id}
              className={classes.historyItem}
              data-undone={event.undone}
              data-testid="history-event"
            >
              <div>
                <span className={classes.historyMove}>{describeMove(event)}</span>
                {event.undone ? (
                  <Text span size="sm">
                    {" "}
                    (undone)
                  </Text>
                ) : null}
                <span className={classes.historyMeta}>
                  By: {sourceLabel(event.source)} · {formatDateTime(event.created_at)}
                  {event.evidence_at ? ` · evidence from ${formatDateTime(event.evidence_at)}` : ""}
                </span>
                {event.reason ? <span className={classes.historyMeta}>{event.reason}</span> : null}
              </div>
              {event.can_undo ? (
                <Button
                  variant="default"
                  size="compact-sm"
                  onClick={() => onUndo(event)}
                  loading={undoingEventId === event.id}
                  aria-label={`Undo the move ${describeMove(event)}`}
                >
                  Undo
                </Button>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
      <ErrorAlert error={undoError} title="The move was not undone" />
    </section>
  );
}

export interface JobDrawerProps {
  /** The card to show; null closes the drawer. */
  card: JobCard | null;
  onClose: () => void;
  onUndo: (card: JobCard, event: BoardEvent) => void;
  undoingEventId: number | null;
  undoError: ApiError | null;
  /** Called after "I applied" moved the card. */
  onApplied: (card: JobCard, transition: Transition) => void;
  /** Called after the job was deleted. */
  onDeleted: (card: JobCard) => void;
}

/** "Estimated salary about €84,500." from the cached estimate, or null. */
function salaryText(card: JobCard): string | null {
  const salary = card.salary;
  if (
    !salary ||
    salary.status !== "ok" ||
    salary.typical === null ||
    salary.typical === undefined
  ) {
    return null;
  }
  const amount = new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: salary.currency || "EUR",
    maximumFractionDigits: 0,
  }).format(salary.typical);
  return `Estimated salary about ${amount}.`;
}

export function JobDrawer({
  card,
  onClose,
  onUndo,
  undoingEventId,
  undoError,
  onApplied,
  onDeleted,
}: JobDrawerProps) {
  const queryClient = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [savedNotes, setSavedNotes] = useState<(SavedNotes & { jobId: number }) | null>(null);
  const jobId = card?.id ?? null;

  const detail = useQuery<JobDetail, ApiError>({
    queryKey: boardKeys.detail(jobId ?? 0),
    queryFn: ({ signal }) => fetchJob(jobId ?? 0, signal),
    enabled: jobId !== null,
  });

  const remove = useMutation<void, ApiError, JobCard>({
    mutationFn: (job) => deleteJob(job.id),
    onSuccess: async (_none, job) => {
      setConfirmDelete(false);
      queryClient.removeQueries({ queryKey: boardKeys.job(job.id) });
      await queryClient.invalidateQueries({ queryKey: boardKeys.board });
      onDeleted(job);
    },
  });

  const job = detail.data && detail.data.id === jobId ? detail.data : null;
  const shown = job ?? card;
  const workflow = shown ? workflowStateForStage(shown.stage) : null;
  const fit = shown ? fitLabel(shown) : null;
  const posting = job?.posting ?? null;
  const salary = shown ? salaryText(shown) : null;
  const facts: [string, string][] = posting
    ? ([
        ["Location", fact(posting.location)],
        ["Remote work", fact(posting.remote_policy)],
        ["Seniority", fact(posting.seniority)],
        ["Salary in the posting", fact(posting.salary_range)],
        ["Visa sponsorship", fact(posting.visa_sponsorship)],
      ].filter((entry): entry is [string, string] => entry[1] !== null) as [string, string][])
    : [];

  return (
    <>
      <Drawer
        opened={card !== null}
        onClose={onClose}
        position="right"
        size="lg"
        title={shown?.title ?? "Job"}
        closeButtonProps={{ "aria-label": "Close details" }}
        trapFocus
        returnFocus
      >
        {shown ? (
          <Stack gap="md" data-testid="job-drawer">
            <div className={classes.drawerHead}>
              <div className={classes.drawerEmployer}>
                <CompanyLogo
                  name={shown.company_known ? shown.company : null}
                  domain={shown.company_domain}
                  size={40}
                />
                <div>
                  <p className={classes.drawerCompany}>{employerLabel(shown)}</p>
                  {whereLabel(shown) ? (
                    <p className={classes.drawerWhere}>{whereLabel(shown)}</p>
                  ) : null}
                </div>
              </div>
              <div className={classes.badges}>
                <StatusBadge kind="stage" value={stageOf(shown)} />
                {workflow && workflow !== "done" ? (
                  <StatusBadge kind="workflow" value={workflow} />
                ) : null}
                {fit ? (
                  <span className={classes.fit} data-tone={fitTone(shown)}>
                    {fit}
                  </span>
                ) : null}
              </div>
              {originHints(shown).length > 0 ? (
                <p className={classes.drawerWhere}>{originHints(shown).join(" · ")}</p>
              ) : null}
            </div>

            <Group gap="xs" wrap="wrap">
              <LinkButton href={`/board/${shown.id}`}>Open job</LinkButton>
              {shown.url ? <ExternalLink href={shown.url}>Open the posting</ExternalLink> : null}
            </Group>

            <ErrorAlert
              error={detail.error}
              title="Couldn't load the job's details"
              onRetry={() => void detail.refetch()}
              retrying={detail.isFetching}
            />

            <section className={classes.drawerSection} aria-labelledby="drawer-posting-title">
              <Title order={3} size="h5" id="drawer-posting-title" className={classes.sectionTitle}>
                Posting
              </Title>
              {detail.isPending ? <Skeleton height={60} /> : null}
              {job && facts.length > 0 ? (
                <dl className={classes.facts}>
                  {facts.map(([label, value]) => (
                    <div key={label} style={{ display: "contents" }}>
                      <dt>{label}</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
              {salary ? (
                <Text size="sm" data-testid="drawer-salary">
                  {salary} The estimate&apos;s range and sources are on the job&apos;s page.
                </Text>
              ) : null}
              {job && facts.length === 0 ? (
                <Text size="sm" c="dimmed">
                  {posting
                    ? "The posting names no location, salary or seniority."
                    : "Location and other facts appear here once the posting has been analysed. Open the job to start the analysis."}
                </Text>
              ) : null}
            </section>

            <section className={classes.drawerSection} aria-labelledby="drawer-notes-title">
              <Title order={3} size="h5" id="drawer-notes-title" className={classes.sectionTitle}>
                Next step and notes
              </Title>
              {job ? (
                <NotesForm
                  key={`${job.id}:${job.updated_at ?? ""}`}
                  job={job}
                  saved={
                    savedNotes?.jobId === job.id && savedNotes.revision === (job.updated_at ?? "")
                      ? savedNotes
                      : null
                  }
                  onSaved={(saved) => setSavedNotes({ ...saved, jobId: job.id })}
                />
              ) : null}
              {detail.isPending ? <Skeleton height={120} /> : null}
            </section>

            {job && stageOf(job) === "saved" ? (
              <AppliedSection job={job} onApplied={(transition) => onApplied(job, transition)} />
            ) : null}

            <HistorySection
              jobId={shown.id}
              onUndo={(event) => onUndo(shown, event)}
              undoingEventId={undoingEventId}
              undoError={undoError}
            />

            <section className={classes.drawerSection} aria-labelledby="drawer-delete-title">
              <Title order={3} size="h5" id="drawer-delete-title" className={classes.sectionTitle}>
                Delete
              </Title>
              <div>
                <Button
                  variant="subtle"
                  color="red"
                  onClick={() => {
                    remove.reset();
                    setConfirmDelete(true);
                  }}
                  aria-label={`Delete job ${shown.title}`}
                >
                  Delete job
                </Button>
              </div>
            </section>
          </Stack>
        ) : null}
      </Drawer>

      <ConfirmDialog
        opened={confirmDelete && card !== null}
        onClose={() => setConfirmDelete(false)}
        onConfirm={() => card && remove.mutate(card)}
        title="Delete this job?"
        confirmLabel="Delete job"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        <strong>{card?.title}</strong> is removed from your board together with its fit analysis,
        drafts, notes, interview practice and research. This can&apos;t be undone.
      </ConfirmDialog>
    </>
  );
}
