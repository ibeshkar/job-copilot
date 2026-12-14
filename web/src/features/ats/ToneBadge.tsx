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

import { Icon } from "@/components";
import type { ReactNode } from "react";

import classes from "./ats.module.css";
import type { Tone } from "./model";

const ICONS: Record<Tone, ReactNode> = {
  red: <Icon icon={IconAlertTriangle} size={14} />,
  amber: <Icon icon={IconAlertTriangle} size={14} />,
  green: <Icon icon={IconCircleCheck} size={14} />,
  blue: <Icon icon={IconInfoCircle} size={14} />,
  neutral: <Icon icon={IconPointFilled} size={14} />,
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
