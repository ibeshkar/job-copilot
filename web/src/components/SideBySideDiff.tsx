// What: an original text and a proposed revision next to each other, with the changed words
//       marked, and Accept / Reject for this one edit.
// Why: the user decides edit by edit and must see exactly what changes. Both texts are shown
//      as plain text (they may quote an uploaded CV). On a narrow screen the two sides stack.

"use client";

import { Button, Group } from "@mantine/core";
import { IconCheck, IconX } from "@tabler/icons-react";
import { useId, useMemo } from "react";

import { describeDiff, wordDiff, type DiffSegment } from "@/lib/diff";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import classes from "./SideBySideDiff.module.css";

export type DiffDecision = "accepted" | "rejected";

export interface SideBySideDiffProps {
  original: string;
  proposed: string;
  /**
   * What is being edited, e.g. "Summary" or "bullet 2". It becomes part of the buttons'
   * accessible names ("Accept change to Summary"), so several diffs on a page stay distinct.
   */
  subject: string;
  originalLabel?: string;
  proposedLabel?: string;
  onAccept?: () => void;
  onReject?: () => void;
  /** The user's current decision; the matching button shows as pressed. */
  decision?: DiffDecision | null;
  /** Disable both buttons (e.g. while saving). */
  disabled?: boolean;
}

function Segments({ segments }: { segments: DiffSegment[] }) {
  return (
    <>
      {segments.map((segment, index) => {
        if (segment.kind === "removed") {
          return (
            <del key={index} className={classes.removed}>
              {segment.text}
            </del>
          );
        }
        if (segment.kind === "added") {
          return (
            <ins key={index} className={classes.added}>
              {segment.text}
            </ins>
          );
        }
        return <span key={index}>{segment.text}</span>;
      })}
    </>
  );
}

export function SideBySideDiff({
  original,
  proposed,
  subject,
  originalLabel = "Original",
  proposedLabel = "Proposed",
  onAccept,
  onReject,
  decision = null,
  disabled = false,
}: SideBySideDiffProps) {
  const id = useId();
  const diff = useMemo(
    () => wordDiff(sanitizeUntrustedText(original), sanitizeUntrustedText(proposed)),
    [original, proposed],
  );
  const summary = describeDiff(diff);

  return (
    <section className={classes.root} aria-label={`Proposed change to ${subject}`}>
      <div className={classes.columns}>
        <div className={classes.side} data-side="original">
          <p className={classes.label} id={`${id}-original`}>
            {originalLabel}
          </p>
          <p className={classes.text} aria-labelledby={`${id}-original`} dir="auto">
            <Segments segments={diff.original} />
          </p>
        </div>
        <div className={classes.side} data-side="proposed">
          <p className={classes.label} id={`${id}-proposed`}>
            {proposedLabel}
          </p>
          <p className={classes.text} aria-labelledby={`${id}-proposed`} dir="auto">
            <Segments segments={diff.proposed} />
          </p>
        </div>
      </div>
      <div className={classes.footer}>
        <p className={classes.summary}>
          {summary}
          {decision ? (
            <>
              {" · "}
              <strong>{decision === "accepted" ? "Accepted" : "Rejected"}</strong>
            </>
          ) : null}
        </p>
        {onAccept || onReject ? (
          <Group gap="xs">
            {onReject ? (
              <Button
                variant={decision === "rejected" ? "light" : "default"}
                color={decision === "rejected" ? "red" : undefined}
                size="xs"
                leftSection={<IconX size={14} aria-hidden="true" />}
                onClick={onReject}
                disabled={disabled}
                aria-pressed={decision === "rejected"}
                aria-label={`Reject change to ${subject}`}
              >
                Reject
              </Button>
            ) : null}
            {onAccept ? (
              <Button
                variant={decision === "accepted" ? "light" : "default"}
                size="xs"
                leftSection={<IconCheck size={14} aria-hidden="true" />}
                onClick={onAccept}
                disabled={disabled || diff.identical}
                aria-pressed={decision === "accepted"}
                aria-label={`Accept change to ${subject}`}
              >
                Accept
              </Button>
            ) : null}
          </Group>
        ) : null}
      </div>
    </section>
  );
}
