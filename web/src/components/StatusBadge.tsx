// What: the one badge for a status — a board stage, a workflow state, or where data came from.
// Why: "Applied", "Needs your review" or "Fixture data" must look and read the same on every
//      page. Each badge carries a text label and an icon, never colour alone. Board stages are
//      drawn by <StageChip> with the stage colours (tokens.ts → stages).

import { Badge, type BadgeProps } from "@mantine/core";
import {
  IconAlertTriangle,
  IconBroadcast,
  IconCheck,
  IconEye,
  IconFlask,
  IconPlayerPause,
  IconRefresh,
  IconUpload,
} from "@tabler/icons-react";
import type { ReactNode } from "react";

import {
  boardStageStyles,
  dataOriginStyles,
  workflowStateStyles,
  type BoardStage,
  type DataOrigin,
  type StatusStyle,
  type WorkflowState,
} from "@/theme/status";

import { Icon } from "./Icon";
import { StageChip } from "./Stage";
import classes from "./StatusBadge.module.css";

export type StatusBadgeProps = (
  | { kind: "stage"; value: BoardStage }
  | { kind: "workflow"; value: WorkflowState }
  | { kind: "origin"; value: DataOrigin }
) & {
  size?: BadgeProps["size"];
  /** Replace the default label (the meaning must stay the same). */
  label?: string;
};

const workflowIcons: Record<WorkflowState, ReactNode> = {
  needs_review: <Icon icon={IconEye} size={16} />,
  running: <Icon icon={IconRefresh} size={16} />,
  failed: <Icon icon={IconAlertTriangle} size={16} />,
  interrupted: <Icon icon={IconPlayerPause} size={16} />,
  done: <Icon icon={IconCheck} size={16} />,
};

const originIcons: Record<DataOrigin, ReactNode> = {
  fixture: <Icon icon={IconFlask} size={16} />,
  live: <Icon icon={IconBroadcast} size={16} />,
  upload: <Icon icon={IconUpload} size={16} />,
};

type NonStageProps = Exclude<StatusBadgeProps, { kind: "stage" }>;

function styleAndIcon(props: NonStageProps): { style: StatusStyle; icon: ReactNode } {
  switch (props.kind) {
    case "workflow":
      return { style: workflowStateStyles[props.value], icon: workflowIcons[props.value] };
    case "origin":
      return { style: dataOriginStyles[props.value], icon: originIcons[props.value] };
  }
}

export function StatusBadge(props: StatusBadgeProps) {
  if (props.kind === "stage") {
    return (
      <StageChip
        stage={props.value}
        label={props.label ?? boardStageStyles[props.value].label}
        size={props.size === "xs" || props.size === "sm" ? "sm" : "md"}
      />
    );
  }
  const { style, icon } = styleAndIcon(props);
  return (
    <Badge
      className={classes.badge}
      size={props.size ?? "lg"}
      leftSection={icon}
      title={style.description}
      data-kind={props.kind}
      data-value={props.value}
      data-tone={style.tone}
    >
      {props.label ?? style.label}
    </Badge>
  );
}
