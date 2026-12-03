// What: a small label with an icon for the ATS review's own vocabulary (severity of a
//       finding, the result of a fact check, the state of a revision).
// Why: these states exist only on this screen, so they are not part of <StatusBadge>. Like
//      there, a state is always text plus an icon, never colour alone, and the colours are
//      the theme's tone variables.

import {
  IconAlertTriangle,
  IconCircleCheck,
  IconInfoCircle,
  IconPointFilled,
} from "@tabler/icons-react";
import type { ReactNode } from "react";

import classes from "./ats.module.css";
import type { Tone } from "./model";

const ICONS: Record<Tone, ReactNode> = {
  red: <IconAlertTriangle size={12} aria-hidden="true" />,
  amber: <IconAlertTriangle size={12} aria-hidden="true" />,
  green: <IconCircleCheck size={12} aria-hidden="true" />,
  blue: <IconInfoCircle size={12} aria-hidden="true" />,
  neutral: <IconPointFilled size={12} aria-hidden="true" />,
};

export interface ToneBadgeProps {
  tone: Tone;
  children: ReactNode;
  /** A sentence for the tooltip. */
  title?: string;
  /** Replace the tone's default icon. */
  icon?: ReactNode;
}

export function ToneBadge({ tone, children, title, icon }: ToneBadgeProps) {
  return (
    <span className={classes.tone} data-tone={tone} title={title}>
      {icon ?? ICONS[tone]}
      {children}
    </span>
  );
}
