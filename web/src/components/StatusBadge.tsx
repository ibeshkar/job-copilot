// What: the one badge for a status — a board stage, a workflow state, or where data came from.
// Why: "Applied", "Needs your review" or "Fixture data" must look and read the same on every
//      page. Each badge carries a text label and an icon, never colour alone.

import { Badge, type BadgeProps } from "@mantine/core";
import {
  IconAlertTriangle,
  IconBroadcast,
  IconCheck,
  IconCircleFilled,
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

const ICON_SIZE = 12;

const workflowIcons: Record<WorkflowState, ReactNode> = {
  needs_review: <IconEye size={ICON_SIZE} aria-hidden="true" />,
  running: <IconRefresh size={ICON_SIZE} aria-hidden="true" />,
  failed: <IconAlertTriangle size={ICON_SIZE} aria-hidden="true" />,
  interrupted: <IconPlayerPause size={ICON_SIZE} aria-hidden="true" />,
  done: <IconCheck size={ICON_SIZE} aria-hidden="true" />,
};

const originIcons: Record<DataOrigin, ReactNode> = {
  fixture: <IconFlask size={ICON_SIZE} aria-hidden="true" />,
  live: <IconBroadcast size={ICON_SIZE} aria-hidden="true" />,
  upload: <IconUpload size={ICON_SIZE} aria-hidden="true" />,
};

function styleAndIcon(props: StatusBadgeProps): { style: StatusStyle; icon: ReactNode } {
  switch (props.kind) {
    case "stage":
      return {
        style: boardStageStyles[props.value],
        icon: <IconCircleFilled size={8} aria-hidden="true" />,
      };
    case "workflow":
      return { style: workflowStateStyles[props.value], icon: workflowIcons[props.value] };
    case "origin":
      return { style: dataOriginStyles[props.value], icon: originIcons[props.value] };
  }
}

export function StatusBadge(props: StatusBadgeProps) {
  const { style, icon } = styleAndIcon(props);
  return (
    <Badge
      className={classes.badge}
      size={props.size ?? "md"}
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
