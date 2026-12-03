// What: every saved revision of the job's drafts — number, who wrote it (AI draft / edited by
//       you), when, what produced it (model, prompt release), whether it is the approved one —
//       with a working-copy download per revision and a side-by-side comparison of any two.
// Why: revisions never change once saved, so "which text did I approve?" always has an exact
//      answer. The approved revision is marked by a badge with its number.
// Used by: DraftPanel.

"use client";

import { Button, NativeSelect } from "@mantine/core";
import { IconCircleCheck, IconDownload } from "@tabler/icons-react";
import { useState } from "react";

import { ErrorAlert, SideBySideDiff } from "@/components";

import { useDraftsQuery } from "./api";
import draft from "./DraftPanel.module.css";
import { authorLabel, bulletsText, formatDateTime, letterText, revisionLabel } from "./model";
import { ToneBadge } from "./parts";
import type { DraftRevision, DraftRevisionSummary } from "./types";
import classes from "./workspace.module.css";

export type ExportFormat = "pdf" | "docx";

export interface RevisionHistoryProps {
  jobId: number;
  /** Newest first, from the snapshot (shown at once; details load after). */
  revisions: readonly DraftRevisionSummary[];
  onDownload: (revision: DraftRevisionSummary, format: ExportFormat) => void;
  downloading: boolean;
}

function provenanceLine(revision: DraftRevision | undefined): string {
  const provenance = revision?.provenance;
  if (!provenance) return "";
  return [
    provenance.model ? `Model: ${provenance.model}` : "",
    provenance.prompt_release ? `Prompts: ${provenance.prompt_release}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function optionLabel(revision: DraftRevisionSummary): string {
  return `${revisionLabel(revision)} · ${authorLabel(revision)}${revision.approved ? " · approved" : ""}`;
}

export function RevisionHistory({
  jobId,
  revisions,
  onDownload,
  downloading,
}: RevisionHistoryProps) {
  const details = useDraftsQuery(jobId, revisions.length > 0);
  const full = new Map((details.data ?? []).map((revision) => [revision.revision_id, revision]));
  const newest = revisions[0];
  const previous = revisions[1];
  const [pick, setPick] = useState<{ from: string; to: string } | null>(null);
  const known = (id: string | undefined): boolean =>
    id !== undefined && revisions.some((revision) => revision.revision_id === id);
  // A choice that names a revision which no longer exists falls back to "previous → newest".
  const fromId = pick && known(pick.from) ? pick.from : (previous?.revision_id ?? "");
  const toId = pick && known(pick.to) ? pick.to : (newest?.revision_id ?? "");
  const from = full.get(fromId);
  const to = full.get(toId);
  const options = revisions.map((revision) => ({
    value: revision.revision_id,
    label: optionLabel(revision),
  }));

  return (
    <section className={classes.cardStack} aria-labelledby="revisions-heading">
      <h3 className={classes.subheading} id="revisions-heading">
        Revisions
      </h3>
      <p className={classes.muted}>
        A revision never changes once it is saved. Every edit you save becomes a new revision; an
        approval belongs to exactly one of them.
      </p>
      <ol className={classes.plainList} aria-label="Saved revisions, newest first" reversed>
        {revisions.map((revision, index) => {
          const provenance = provenanceLine(full.get(revision.revision_id));
          return (
            <li
              key={revision.revision_id}
              className={draft.revision}
              data-revision={revision.version}
              data-approved={revision.approved ? "true" : undefined}
            >
              <div className={draft.revisionMain}>
                <span className={draft.revisionName}>{revisionLabel(revision)}</span>
                <span>{authorLabel(revision)}</span>
                {revision.approved ? (
                  <ToneBadge
                    tone="green"
                    value="approved"
                    icon={<IconCircleCheck size={12} aria-hidden="true" />}
                  >
                    Approved
                  </ToneBadge>
                ) : null}
                {index === 0 ? <ToneBadge tone="neutral">Newest</ToneBadge> : null}
              </div>
              <div className={draft.revisionMeta}>
                <span>{formatDateTime(revision.created_at)}</span>
                {provenance ? <span>{provenance}</span> : null}
              </div>
              <div className={classes.actions}>
                <Button
                  variant="subtle"
                  size="compact-xs"
                  leftSection={<IconDownload size={14} aria-hidden="true" />}
                  onClick={() => onDownload(revision, "pdf")}
                  disabled={downloading}
                  aria-label={`Download revision ${revision.version} as PDF (working copy)`}
                >
                  PDF
                </Button>
                <Button
                  variant="subtle"
                  size="compact-xs"
                  leftSection={<IconDownload size={14} aria-hidden="true" />}
                  onClick={() => onDownload(revision, "docx")}
                  disabled={downloading}
                  aria-label={`Download revision ${revision.version} as Word (working copy)`}
                >
                  Word
                </Button>
              </div>
            </li>
          );
        })}
      </ol>

      <ErrorAlert
        error={details.error}
        title="Couldn't load the revisions' details"
        onRetry={() => void details.refetch()}
        retrying={details.isFetching}
      />

      {revisions.length >= 2 ? (
        <details className={classes.details} data-testid="revision-compare">
          <summary>Compare two revisions</summary>
          <div className={classes.cardStack}>
            <div className={draft.comparePick}>
              <NativeSelect
                label="From"
                data={options}
                value={fromId}
                onChange={(event) => setPick({ from: event.currentTarget.value, to: toId })}
              />
              <NativeSelect
                label="To"
                data={options}
                value={toId}
                onChange={(event) => setPick({ from: fromId, to: event.currentTarget.value })}
              />
            </div>
            {from && to ? (
              <>
                <SideBySideDiff
                  subject="Cover letter"
                  original={letterText(from.cover_letter)}
                  proposed={letterText(to.cover_letter)}
                  originalLabel={`${revisionLabel(from)} · cover letter`}
                  proposedLabel={`${revisionLabel(to)} · cover letter`}
                />
                <SideBySideDiff
                  subject="CV bullets"
                  original={bulletsText(from.cv_bullets)}
                  proposed={bulletsText(to.cv_bullets)}
                  originalLabel={`${revisionLabel(from)} · CV bullets`}
                  proposedLabel={`${revisionLabel(to)} · CV bullets`}
                />
              </>
            ) : (
              <p className={classes.muted} role="status">
                {details.isPending ? "Loading the revisions…" : "Choose two revisions to compare."}
              </p>
            )}
          </div>
        </details>
      ) : null}
    </section>
  );
}
