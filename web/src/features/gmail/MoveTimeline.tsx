// What: "What happened": every email that was applied to a card, newest first — the card,
//       previous stage -> new stage, the email's date, the source email reference, the
//       reason the card moved, and Undo.
// Why: an automatic move must be explainable and reversible. Undo asks first and is offered
//      only while the move is the card's most recent one; otherwise the entry says why not.
// Used by: GmailView.tsx.

"use client";

import { Button, Skeleton, Title } from "@mantine/core";
import Link from "next/link";
import { useState } from "react";

import { CompanyLogo, ConfirmDialog, ErrorAlert, StatusBadge, UntrustedText } from "@/components";

import { cardHref, formatDateTime, stageLabel } from "./format";
import classes from "./gmail.module.css";
import { EvidenceFacts, MessageSummary } from "./MessageFacts";
import { Notice } from "./Notice";
import { useBoardCards, useGmailEvidence, useUndoMove } from "./queries";
import { StageChange } from "./StageChange";
import { buildTimeline, cardsById, UNDO_SUPERSEDED_TEXT, type TimelineEntry } from "./timeline";

/** How many entries are shown before "Show all": the newest changes are the ones asked about. */
export const TIMELINE_INITIAL_ENTRIES = 5;

/** Said beside the timeline: the two things the sync never concludes. */
export const NEVER_INFERRED_TEXT =
  "A card moves only when an email clearly confirms a stage. Silence is never treated as a rejection, and a recruiter's interest alone never creates an application.";

function CardHeading({ entry }: { entry: TimelineEntry }) {
  if (entry.jobId !== null && entry.cardExists) {
    return (
      <Link href={cardHref(entry.jobId)} className={classes.cardLink}>
        <UntrustedText as="span" text={entry.cardTitle} preserveLineBreaks={false} />
      </Link>
    );
  }
  return <UntrustedText as="span" text={entry.cardTitle} preserveLineBreaks={false} />;
}

function Entry({
  entry,
  onUndo,
}: {
  entry: TimelineEntry;
  onUndo: (entry: TimelineEntry) => void;
}) {
  const { evidence, move } = entry;
  return (
    <li
      className={classes.item}
      data-testid="gmail-timeline-entry"
      data-job-id={entry.jobId ?? undefined}
      data-message-id={evidence.message_id}
      data-undo={entry.undo ?? "none"}
    >
      <div className={classes.itemHead}>
        <div className={classes.itemLead}>
          <CompanyLogo name={evidence.employer} domain={evidence.company_domain} />
          <Title order={3} size="h5" className={classes.itemTitle}>
            <CardHeading entry={entry} />
          </Title>
        </div>
        <StatusBadge kind="origin" value={evidence.data_origin} size="sm" />
      </div>

      <dl className={classes.detail}>
        {move ? (
          <>
            <dt>{evidence.created_card ? "New card, moved" : "Moved"}</dt>
            <dd>
              <StageChange from={move.from_status} to={move.to_status} undone={move.undone} />
            </dd>
            <dt>Email date</dt>
            <dd data-testid="gmail-move-date">
              <time dateTime={move.evidence_at ?? evidence.date}>
                {formatDateTime(move.evidence_at ?? evidence.date)}
              </time>
            </dd>
            <dt>Source email</dt>
            <dd data-testid="gmail-move-source">
              <code className={classes.code}>
                {move.source_ref ?? `gmail:${evidence.message_id}`}
              </code>
            </dd>
            <dt>Why it moved</dt>
            <dd data-testid="gmail-move-reason">
              <UntrustedText as="span" text={move.reason} preserveLineBreaks={false} />
            </dd>
          </>
        ) : (
          <>
            <dt>Linked, not moved</dt>
            <dd>
              <UntrustedText
                as="span"
                text={evidence.outcome_reason || "The message confirms no new stage."}
                preserveLineBreaks={false}
              />
            </dd>
            <dt>Source email</dt>
            <dd>
              <code className={classes.code}>{`gmail:${evidence.message_id}`}</code>
            </dd>
          </>
        )}
      </dl>

      <MessageSummary message={evidence} />
      <EvidenceFacts signals={evidence.signals} reqId={evidence.req_id} />

      {move && entry.undo === "available" ? (
        <div className={classes.actions}>
          <Button
            variant="default"
            size="xs"
            onClick={() => onUndo(entry)}
            aria-label={`Undo the move of ${entry.cardTitle} to ${stageLabel(move.to_status)}`}
          >
            Undo this move
          </Button>
        </div>
      ) : null}
      {move && entry.undo === "undone" ? (
        <p className={classes.plain} data-testid="gmail-move-undone">
          <strong>Undone.</strong> The card went back to {stageLabel(move.from_status)}; this email
          will not move it again.
        </p>
      ) : null}
      {move && entry.undo === "superseded" ? (
        <p className={classes.muted} data-testid="gmail-move-no-undo">
          {UNDO_SUPERSEDED_TEXT}
        </p>
      ) : null}
    </li>
  );
}

export interface MoveTimelineProps {
  enabled?: boolean;
}

export function MoveTimeline({ enabled = true }: MoveTimelineProps) {
  const evidence = useGmailEvidence(enabled);
  const board = useBoardCards(enabled);
  const undo = useUndoMove();
  const [pending, setPending] = useState<TimelineEntry | null>(null);
  const [undoneText, setUndoneText] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  const entries = buildTimeline(evidence.data?.items ?? [], cardsById(board.data?.columns));
  const visible = showAll ? entries : entries.slice(0, TIMELINE_INITIAL_ENTRIES);
  const total = evidence.data?.total ?? 0;
  const shown = evidence.data?.items.length ?? 0;

  const closeDialog = (): void => {
    setPending(null);
    undo.reset();
  };

  const confirmUndo = (): void => {
    if (!pending?.move) return;
    undo.mutate(pending.move.event_id, {
      onSuccess: (result) => {
        setUndoneText(result.message);
        setPending(null);
      },
    });
  };

  return (
    <section className={classes.section} aria-labelledby="gmail-timeline-title">
      <Title order={2} size="h3" id="gmail-timeline-title" className={classes.sectionTitle}>
        What happened
      </Title>
      <p className={classes.lead} data-testid="gmail-never-inferred">
        {NEVER_INFERRED_TEXT}
      </p>

      {undoneText ? (
        <Notice tone="green" role="status" testId="gmail-undo-outcome">
          <p>{undoneText}</p>
        </Notice>
      ) : null}

      {evidence.isPending ? (
        <div role="status" aria-label="Loading what happened">
          <Skeleton height={96} />
        </div>
      ) : evidence.error ? (
        <ErrorAlert
          error={evidence.error}
          title="Couldn't load what happened"
          onRetry={() => void evidence.refetch()}
          retrying={evidence.isFetching}
        />
      ) : entries.length === 0 ? (
        <p className={classes.plain} data-testid="gmail-timeline-empty">
          No email has changed a card yet.
        </p>
      ) : (
        <>
          <ol className={classes.list} aria-label="Card changes caused by email, newest first">
            {visible.map((entry) => (
              <Entry key={entry.id} entry={entry} onUndo={setPending} />
            ))}
          </ol>
          {entries.length > TIMELINE_INITIAL_ENTRIES ? (
            <div className={classes.actions}>
              <Button
                variant="subtle"
                size="xs"
                aria-expanded={showAll}
                onClick={() => setShowAll((value) => !value)}
              >
                {showAll
                  ? `Show only the newest ${TIMELINE_INITIAL_ENTRIES} changes`
                  : `Show all ${entries.length} changes`}
              </Button>
            </div>
          ) : null}
          {total > shown ? (
            <p className={classes.muted}>
              Showing the newest {shown} of {total} kept messages.
            </p>
          ) : null}
        </>
      )}

      <ConfirmDialog
        opened={pending !== null}
        onClose={closeDialog}
        onConfirm={confirmUndo}
        title="Undo this move?"
        confirmLabel="Undo the move"
        loading={undo.isPending}
        error={undo.error}
      >
        {pending?.move ? (
          <>
            <UntrustedText as="span" text={pending.cardTitle} preserveLineBreaks={false} /> goes
            back from {stageLabel(pending.move.to_status)} to {stageLabel(pending.move.from_status)}
            . This counts as your own correction: the same email will not move the card again.
          </>
        ) : null}
      </ConfirmDialog>
    </section>
  );
}
