// What: how a board stage looks everywhere — a coloured dot with the stage's name
//       (<StageDot>, column titles and lists) or a tinted chip (<StageChip>, cards, Inbox events,
//       job details).
// Why: the four mockup stages (Saved, Applied, Interview, Offer) plus the neutral Closed stage
//      (Rejected) use the same colours on every page. Colour is never the only signal: both
//      always carry the stage's name, and the dot is hidden from screen readers.
// Used by: StatusBadge (kind="stage"), the board, Inbox and job details.

import type { ReactNode } from "react";

import { boardStageStyles, boardStageTokens, type BoardStage } from "@/theme/status";

import classes from "./Stage.module.css";

export interface StageDotProps {
  stage: BoardStage;
  /** Replaces the stage's name (the meaning must stay the same, e.g. "Closed"). */
  label?: ReactNode;
  /** Shown after the label in a count pill, e.g. the number of cards in a column. */
  count?: number;
  /** Text size: `md` for column titles (18/24 semibold, 14 px dot), `sm` for lists (14/20). */
  size?: "sm" | "md";
  className?: string;
}

export function StageDot({ stage, label, count, size = "md", className }: StageDotProps) {
  return (
    <span
      className={[classes.dotLabel, className].filter(Boolean).join(" ")}
      data-stage={boardStageTokens[stage]}
      data-size={size}
    >
      <span className={classes.dot} aria-hidden="true" />
      <span className={classes.dotText}>{label ?? boardStageStyles[stage].label}</span>
      {count !== undefined ? (
        <span className={classes.count} data-numeric>
          {count}
        </span>
      ) : null}
    </span>
  );
}

export interface StageChipProps {
  stage: BoardStage;
  /** Replaces the stage's name (the meaning must stay the same, e.g. "Offer received"). */
  label?: ReactNode;
  /** An icon before the label, e.g. <Icon icon={IconCheck} size={16} />. */
  icon?: ReactNode;
  size?: "sm" | "md";
  className?: string;
}

export function StageChip({ stage, label, icon, size = "md", className }: StageChipProps) {
  return (
    <span
      className={[classes.chip, className].filter(Boolean).join(" ")}
      data-stage={boardStageTokens[stage]}
      data-size={size}
      data-kind="stage"
      data-value={stage}
      title={boardStageStyles[stage].description}
    >
      {icon}
      {label ?? boardStageStyles[stage].label}
    </span>
  );
}
