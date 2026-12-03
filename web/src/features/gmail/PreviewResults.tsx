// What: the import preview: the historical matches of the chosen period, grouped by what an
//       import would do with each message, with the evidence for each.
// Why: nothing is imported before the user saw this and chose to import.
// Used by: ImportSetup.tsx.

import { Title } from "@mantine/core";

import { StatusBadge, UntrustedText } from "@/components";

import { windowText } from "./format";
import classes from "./gmail.module.css";
import { MessageSummary } from "./MessageFacts";
import { Notice } from "./Notice";
import { groupPreview, previewIsEmpty, unrelatedCount, type PreviewGroup } from "./preview";
import { Stage } from "./StageChange";
import type { GmailPreview, GmailPreviewRow } from "./types";

function PreviewRow({ row, groupKey }: { row: GmailPreviewRow; groupKey: PreviewGroup["key"] }) {
  return (
    <li className={classes.item} data-testid="gmail-preview-row" data-message-id={row.message_id}>
      <MessageSummary message={row} />
      <dl className={classes.detail}>
        {row.card_label ? (
          <>
            <dt>{groupKey === "create" ? "New card" : "Card"}</dt>
            <dd>
              <UntrustedText as="span" text={row.card_label} preserveLineBreaks={false} />
            </dd>
          </>
        ) : null}
        {row.proposed_status && groupKey !== "left_out" ? (
          <>
            <dt>Confirms</dt>
            <dd>
              <Stage status={row.proposed_status} />
            </dd>
          </>
        ) : null}
        {row.reason ? (
          <>
            <dt>Why</dt>
            <dd>
              <UntrustedText as="span" text={row.reason} preserveLineBreaks={false} />
            </dd>
          </>
        ) : null}
      </dl>
    </li>
  );
}

export interface PreviewResultsProps {
  preview: GmailPreview;
  /** The "create cards for past applications" choice, to show its effect. */
  createCards: boolean;
}

export function PreviewResults({ preview, createCards }: PreviewResultsProps) {
  const groups = groupPreview(preview.rows, { createCards });
  const unrelated = unrelatedCount(preview);
  const period = windowText(preview.window_after, preview.window_before);

  return (
    <div className={classes.section} data-testid="gmail-preview">
      <div className={classes.sectionHeader}>
        <p className={classes.plain}>
          <strong>
            {preview.rows.length} {preview.rows.length === 1 ? "message" : "messages"} about
            applications
          </strong>{" "}
          in: {period}
          {preview.label_name ? (
            <>
              , label{" "}
              <UntrustedText as="span" text={preview.label_name} preserveLineBreaks={false} />
            </>
          ) : null}
          .
        </p>
        <StatusBadge kind="origin" value={preview.data_origin} size="sm" />
      </div>

      {previewIsEmpty(preview) ? (
        <Notice tone="neutral" title="No application mail was found in this period">
          <p>
            Try an earlier start date or remove the label. You can also import now: then only new
            mail is tracked.
          </p>
        </Notice>
      ) : null}
      {!preview.complete ? (
        <Notice tone="amber">
          <p>
            The preview stopped after {preview.scanned} messages. The import looks at all of them.
          </p>
        </Notice>
      ) : null}

      {groups.map((group) => (
        <div
          key={group.key}
          className={classes.group}
          data-testid={`gmail-preview-group-${group.key}`}
        >
          <Title order={4} size="h5" className={classes.subTitle}>
            {group.title} ({group.rows.length})
          </Title>
          <p className={classes.muted}>{group.description}</p>
          {group.rows.length > 0 ? (
            <ul className={classes.list} aria-label={group.title}>
              {group.rows.map((row) => (
                <PreviewRow key={row.message_id} row={row} groupKey={group.key} />
              ))}
            </ul>
          ) : (
            <p className={classes.plain}>None in this period.</p>
          )}
        </div>
      ))}

      {unrelated > 0 || preview.already_imported > 0 ? (
        <p className={classes.muted}>
          {unrelated > 0
            ? `${unrelated} more ${unrelated === 1 ? "message" : "messages"} matched the search but turned out not to be application mail (for example a recruiter's first contact). Nothing is kept about them. `
            : ""}
          {preview.already_imported > 0
            ? `${preview.already_imported} ${preview.already_imported === 1 ? "message was" : "messages were"} imported before and ${preview.already_imported === 1 ? "is" : "are"} not listed again.`
            : ""}
        </p>
      ) : null}
    </div>
  );
}
