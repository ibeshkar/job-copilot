// What: "previous stage -> new stage" with the board's own stage badges.
// Why: the same words and colours as the board; the arrow is read as "to".

import { VisuallyHidden } from "@mantine/core";
import { IconArrowRight } from "@tabler/icons-react";

import { StatusBadge, UntrustedText } from "@/components";
import { isBoardStage } from "@/theme/status";

import classes from "./gmail.module.css";

export function Stage({ status }: { status: string }) {
  if (isBoardStage(status)) return <StatusBadge kind="stage" value={status} size="sm" />;
  // A stage this client does not know: show the server's word as plain text.
  return <UntrustedText as="span" text={status} preserveLineBreaks={false} />;
}

export interface StageChangeProps {
  from: string;
  to: string;
  /** Strike the change through (it was undone). */
  undone?: boolean;
}

export function StageChange({ from, to, undone = false }: StageChangeProps) {
  return (
    <span
      className={[classes.stages, undone ? classes.undone : ""].filter(Boolean).join(" ")}
      data-testid="stage-change"
      data-from={from}
      data-to={to}
    >
      <VisuallyHidden>from </VisuallyHidden>
      <Stage status={from} />
      <span className={classes.arrow}>
        <IconArrowRight size={14} aria-hidden="true" />
        <VisuallyHidden>to</VisuallyHidden>
      </span>
      <Stage status={to} />
    </span>
  );
}
