// What: the "Edits" view: every proposed edit with the current and the proposed text side
//       by side, the reason, the result of the fact check, and Accept / Reject for that one
//       edit; a form for the user's own wording of a line; the revision history.
// Why: nothing changes in the CV without a decision on that single edit. There is no
//      "accept all". The original revision is never changed and can always be opened; the
//      current and the approved revision are labelled.

"use client";

import { Button, NativeSelect, Textarea, Title } from "@mantine/core";
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";

import { ErrorAlert, SideBySideDiff, StatusBadge, UntrustedText } from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";

import { useCvRevision, useDecideSuggestion, useProposeWording } from "./api";
import classes from "./ats.module.css";
import {
  FILE_TYPE_LABEL,
  SUGGESTION_SOURCE_LABEL,
  describeGrounding,
  formatDate,
  groupSuggestions,
  pendingSuggestions,
  plural,
  unsupportedItemsFromMessage,
} from "./model";
import { ToneBadge } from "./ToneBadge";
import type { CvReview, CvRevision, CvRevisionSummary, CvSuggestion } from "./types";

// ---------------------------------------------------------------- one edit

export interface SuggestionCardProps {
  suggestion: CvSuggestion;
  documentId: number;
  headingLevel?: 3 | 4;
}

export function SuggestionCard({ suggestion, documentId, headingLevel = 3 }: SuggestionCardProps) {
  const titleId = useId();
  const decide = useDecideSuggestion(documentId);
  const grounding = describeGrounding(suggestion.grounding);
  const decision = suggestion.status === "pending" ? null : suggestion.status;
  const flagged = [...grounding.unsupported, ...grounding.newWords];

  return (
    <article
      className={classes.card}
      aria-labelledby={titleId}
      data-suggestion={suggestion.id}
      data-status={suggestion.status}
    >
      <div className={classes.cardHeader}>
        <Title order={headingLevel} size="h4" id={titleId} className={classes.cardTitle}>
          <UntrustedText as="span" text={suggestion.title} preserveLineBreaks={false} />
        </Title>
        <div className={classes.badges}>
          {suggestion.status === "pending" ? (
            <StatusBadge kind="workflow" value="needs_review" label="Needs your decision" />
          ) : suggestion.status === "accepted" ? (
            <ToneBadge tone="green">Accepted: in the current revision</ToneBadge>
          ) : (
            <ToneBadge tone="neutral">Rejected: not in your CV</ToneBadge>
          )}
        </div>
      </div>

      <UntrustedText text={suggestion.reason} className={classes.note} />

      <SideBySideDiff
        original={suggestion.original_text}
        proposed={suggestion.proposed_text}
        subject={suggestion.title}
        originalLabel="Current text"
        proposedLabel="Proposed text"
        decision={decision}
        disabled={decide.isPending}
        onAccept={() => decide.mutate({ suggestionId: suggestion.id, accept: true })}
        onReject={() => decide.mutate({ suggestionId: suggestion.id, accept: false })}
      />

      <div className={classes.section} data-grounding={suggestion.grounding.status}>
        <p className={classes.note}>
          <ToneBadge tone={grounding.tone}>{grounding.label}</ToneBadge> {grounding.detail}
        </p>
        {flagged.length > 0 ? (
          <ul
            className={classes.chips}
            aria-label={grounding.unsupported.length > 0 ? "Not in your CV" : "New words"}
          >
            {grounding.unsupported.map((item) => (
              <li key={`u-${item}`} className={classes.chip} data-tone="red">
                <UntrustedText as="span" text={item} preserveLineBreaks={false} />
              </li>
            ))}
            {grounding.newWords.map((item) => (
              <li key={`n-${item}`} className={classes.chip}>
                <UntrustedText as="span" text={item} preserveLineBreaks={false} />
              </li>
            ))}
          </ul>
        ) : null}
        <p className={`${classes.note} ${classes.muted}`}>
          {SUGGESTION_SOURCE_LABEL[suggestion.source]}
        </p>
      </div>

      {decide.isSuccess ? (
        <p className={classes.statusLine} role="status">
          {decide.data.suggestion.status === "accepted" ? "Accepted." : "Rejected."}{" "}
          {decide.data.revision_created
            ? `Revision ${decide.data.revision.number} is now the current revision and is not approved yet.`
            : `The current revision is unchanged (revision ${decide.data.revision.number}).`}{" "}
          The original is kept.
        </p>
      ) : null}
      <ErrorAlert error={decide.error} title="Your decision was not saved" />
    </article>
  );
}

function SuggestionList({
  suggestions,
  documentId,
  label,
}: {
  suggestions: readonly CvSuggestion[];
  documentId: number;
  label: string;
}) {
  return (
    <ul className={classes.plainList} aria-label={label}>
      {suggestions.map((suggestion) => (
        <li key={suggestion.id}>
          <SuggestionCard suggestion={suggestion} documentId={documentId} />
        </li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------- own wording

interface WordingDraft {
  blockId: string;
  text: string;
}

export interface OwnWordingFormProps {
  documentId: number;
  /** The current revision: its blocks are the lines that can be reworded. */
  head: CvRevision;
  /** Part of the draft key: stays the same while the document lives. */
  originalRevisionId: number;
}

function shorten(text: string, max = 70): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > max ? `${clean.slice(0, max - 1).trimEnd()}…` : clean;
}

export function OwnWordingForm({ documentId, head, originalRevisionId }: OwnWordingFormProps) {
  const user = useUser();
  const blocks = useMemo(() => head.content.blocks ?? [], [head]);
  const [blockId, setBlockId] = useState(blocks[0]?.id ?? "");
  const [text, setText] = useState("");
  const [sent, setSent] = useState(0);
  const propose = useProposeWording(documentId);

  const value = useMemo<WordingDraft>(() => ({ blockId, text }), [blockId, text]);
  const draft = useDraftAutosave<WordingDraft>(
    draftKey({
      userId: user.id,
      resource: `ats:${documentId}:own-wording`,
      revision: originalRevisionId,
    }),
    value,
    {
      onRestore: (stored) => {
        if (typeof stored?.text !== "string") return;
        setText(stored.text);
        if (typeof stored.blockId === "string") setBlockId(stored.blockId);
      },
    },
  );
  // After a wording was stored on the server the form is empty again: forget the draft.
  const clearDraft = draft.clear;
  useEffect(() => {
    if (sent > 0) clearDraft();
  }, [sent, clearDraft]);

  // Block ids stay the same across revisions; if the chosen line is gone, fall back to the first.
  const selected = blocks.find((block) => block.id === blockId) ?? blocks[0] ?? null;
  const fieldError =
    propose.error?.code === "invalid_input" ? propose.error.fields.text : undefined;
  const unsupported = unsupportedItemsFromMessage(fieldError);
  const trimmed = text.trim();

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (!selected || !trimmed || propose.isPending) return;
    propose.mutate(
      { blockId: selected.id, text: trimmed },
      {
        onSuccess: () => {
          setText("");
          setSent((count) => count + 1);
        },
      },
    );
  };

  if (blocks.length === 0) return null;

  return (
    <form className={classes.form} onSubmit={submit} noValidate data-testid="ats-own-wording">
      <NativeSelect
        label="Line to reword"
        description="The lines of the current revision."
        value={selected?.id ?? ""}
        onChange={(event) => {
          setBlockId(event.currentTarget.value);
          propose.reset();
        }}
        data={blocks.map((block, index) => ({
          value: block.id,
          label: `${index + 1}. ${shorten(block.text)}`,
        }))}
      />
      {selected ? (
        <div>
          <p className={`${classes.note} ${classes.muted}`}>Current text of this line</p>
          <UntrustedText as="blockquote" text={selected.text} className={classes.excerpt} />
        </div>
      ) : null}
      <Textarea
        label="Your wording"
        description="Figures, dates, names and skills must already be in your CV or in facts you confirmed. Ordinary words are fine."
        value={text}
        onChange={(event) => {
          setText(event.currentTarget.value);
          if (propose.isError) propose.reset();
        }}
        rows={3}
        resize="vertical"
        maxLength={2000}
        error={fieldError}
      />
      {unsupported.length > 0 ? (
        <div role="alert" data-testid="ats-unsupported">
          <p className={classes.fieldNote}>
            Not in your CV: your text is kept so you can change it.
          </p>
          <ul className={classes.chips} aria-label="Not in your CV">
            {unsupported.map((item) => (
              <li key={item} className={classes.chip} data-tone="red">
                <UntrustedText as="span" text={item} preserveLineBreaks={false} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {propose.isError && !fieldError ? (
        <ErrorAlert
          error={propose.error}
          title="Your wording was not added"
          onRetry={() => selected && propose.mutate({ blockId: selected.id, text: trimmed })}
          retrying={propose.isPending}
        />
      ) : null}
      <div className={classes.actions}>
        <Button type="submit" variant="default" loading={propose.isPending} disabled={!trimmed}>
          Check and add as an edit
        </Button>
        {draft.hasDraft && trimmed ? (
          <span className={`${classes.note} ${classes.muted}`}>
            Unsent wording is kept in this browser.
          </span>
        ) : null}
      </div>
      {propose.isSuccess ? (
        <p className={classes.statusLine} role="status">
          Added as a pending edit. Accept or reject it in the list above.
        </p>
      ) : null}
    </form>
  );
}

// ---------------------------------------------------------------- revision history

function RevisionText({ revisionId, number }: { revisionId: number; number: number }) {
  const revision = useCvRevision(revisionId);
  if (revision.isPending) {
    return (
      <p className={classes.note} role="status">
        Loading the text of revision {number}…
      </p>
    );
  }
  if (revision.isError) {
    return (
      <ErrorAlert
        error={revision.error}
        title="The revision's text didn't load"
        onRetry={() => void revision.refetch()}
        retrying={revision.isFetching}
      />
    );
  }
  return (
    <div
      className={classes.revisionText}
      tabIndex={0}
      role="region"
      aria-label={`Text of revision ${number}`}
      data-testid={`ats-revision-text-${number}`}
    >
      <UntrustedText as="div" text={revision.data.text} />
    </div>
  );
}

export interface RevisionHistoryProps {
  revisions: readonly CvRevisionSummary[];
}

export function RevisionHistory({ revisions }: RevisionHistoryProps) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <ol className={classes.plainList} aria-label="Revisions" data-testid="ats-revisions">
      {revisions.map((revision) => {
        const expanded = open === revision.id;
        const exported = revision.exported ?? [];
        return (
          <li
            key={revision.id}
            className={classes.revision}
            data-head={revision.is_head ? "true" : undefined}
            data-approved={revision.approved ? "true" : undefined}
            data-revision={revision.number}
          >
            <div className={classes.cardHeader}>
              <p className={classes.reviewName}>
                Revision {revision.number}
                {revision.kind === "original" ? (
                  <ToneBadge tone="neutral">Original: kept as uploaded</ToneBadge>
                ) : null}
                {revision.is_head ? <ToneBadge tone="blue">Current</ToneBadge> : null}
                {revision.approved ? (
                  <ToneBadge tone="green">
                    Approved{revision.approved_at ? ` ${formatDate(revision.approved_at)}` : ""}
                  </ToneBadge>
                ) : null}
              </p>
              <Button
                variant="subtle"
                size="compact-sm"
                aria-expanded={expanded}
                onClick={() => setOpen(expanded ? null : revision.id)}
              >
                {expanded ? "Hide" : "View"} text of revision {revision.number}
              </Button>
            </div>
            <UntrustedText text={revision.change_note} className={classes.reviewMeta} />
            {exported.length > 0 ? (
              <p className={classes.reviewMeta}>
                Exported as {exported.map((type) => FILE_TYPE_LABEL[type]).join(" and ")}.
              </p>
            ) : null}
            {expanded ? <RevisionText revisionId={revision.id} number={revision.number} /> : null}
          </li>
        );
      })}
    </ol>
  );
}

// ---------------------------------------------------------------- the view

export interface EditsPanelProps {
  review: CvReview;
  revisions: readonly CvRevisionSummary[];
  revisionsError?: unknown;
  onRetryRevisions?: () => void;
  onOpenExport: () => void;
  onOpenTailoring: () => void;
}

export function EditsPanel({
  review,
  revisions,
  revisionsError,
  onRetryRevisions,
  onOpenExport,
  onOpenTailoring,
}: EditsPanelProps) {
  const documentId = review.document.id;
  const groups = groupSuggestions(review.suggestions);
  const pending = pendingSuggestions(review.suggestions).length;
  const head = review.head_revision ?? null;
  const originalId = review.document.original_revision_id ?? head?.id ?? 0;

  return (
    <div className={classes.stack}>
      <section className={classes.section} aria-labelledby="ats-edits-status">
        <Title order={2} size="h3" id="ats-edits-status" className={classes.sectionTitle}>
          Proposed edits
        </Title>
        <p className={classes.statusLine} role="status" data-testid="ats-edits-status-line">
          {pending > 0
            ? `${plural(pending, "edit")} ${pending === 1 ? "waits" : "wait"} for your decision.`
            : "Every edit has a decision."}{" "}
          {head
            ? `The current revision is ${head.number}${head.approved ? " (approved)" : " (not approved yet)"}.`
            : ""}{" "}
          Decide each edit on its own; your original is kept whatever you choose.
        </p>
        {pending === 0 ? (
          <div className={classes.actions}>
            <Button onClick={onOpenExport}>Continue to approve and export</Button>
          </div>
        ) : null}
      </section>

      <section className={classes.section} aria-labelledby="ats-edits-parse">
        <Title order={2} size="h3" id="ats-edits-parse" className={classes.sectionTitle}>
          Parseability edits
        </Title>
        <p className={classes.lead}>
          Computed from your file. They move or tidy your own text; they do not add or reword facts.
        </p>
        {groups.parseability.length === 0 ? (
          <p className={classes.note}>No edit is proposed for this file.</p>
        ) : (
          <SuggestionList
            suggestions={groups.parseability}
            documentId={documentId}
            label="Parseability edits"
          />
        )}
      </section>

      <section className={classes.section} aria-labelledby="ats-edits-tailoring">
        <Title order={2} size="h3" id="ats-edits-tailoring" className={classes.sectionTitle}>
          Optional: tailoring edits
        </Title>
        <p className={classes.lead}>
          Created only when you answered “yes” to a question about a skill a job posting names. Each
          one still needs your decision here.
        </p>
        {groups.tailoring.length === 0 ? (
          <div className={classes.actions}>
            <span className={classes.note}>No tailoring edit yet.</span>
            <Button variant="default" onClick={onOpenTailoring}>
              Open Tailor to job
            </Button>
          </div>
        ) : (
          <SuggestionList
            suggestions={groups.tailoring}
            documentId={documentId}
            label="Tailoring edits"
          />
        )}
      </section>

      <section className={classes.section} aria-labelledby="ats-edits-own">
        <Title order={2} size="h3" id="ats-edits-own" className={classes.sectionTitle}>
          Your own wording
        </Title>
        <p className={classes.lead}>
          Reword one line yourself. The new text is checked against your CV: a figure, date, name or
          skill that is not there is refused and shown to you.
        </p>
        {groups.ownWording.length > 0 ? (
          <SuggestionList
            suggestions={groups.ownWording}
            documentId={documentId}
            label="Your own wording"
          />
        ) : null}
        {head ? (
          <OwnWordingForm documentId={documentId} head={head} originalRevisionId={originalId} />
        ) : null}
      </section>

      <section className={classes.section} aria-labelledby="ats-edits-history">
        <Title order={2} size="h3" id="ats-edits-history" className={classes.sectionTitle}>
          Revision history
        </Title>
        <p className={classes.lead}>
          Every accepted or withdrawn edit makes a new revision. Revision 1 is your file as uploaded
          and is never changed.
        </p>
        <ErrorAlert
          error={revisionsError}
          title="The revision history didn't load"
          onRetry={onRetryRevisions}
        />
        <RevisionHistory revisions={revisions} />
      </section>
    </div>
  );
}
