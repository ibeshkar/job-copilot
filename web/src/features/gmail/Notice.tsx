// What: a short note with a tone (information, success, attention), text and an icon.
// Why: confirmations and explanations on the Gmail page sit beside the step they belong to.
//      Failures of a request use <ErrorAlert>; this is for everything else.

import {
  IconAlertTriangle,
  IconCircleCheck,
  IconInfoCircle,
  IconSettings,
} from "@tabler/icons-react";
import type { ReactNode } from "react";

import { Icon } from "@/components";

import classes from "./gmail.module.css";

export type NoticeTone = "neutral" | "blue" | "green" | "amber" | "red";

export interface NoticeProps {
  tone?: NoticeTone;
  title?: string;
  children: ReactNode;
  /** "status" is announced politely, "alert" at once; omit for text that is always there. */
  role?: "status" | "alert";
  icon?: "info" | "check" | "warning" | "setup";
  testId?: string;
}

const ICONS = {
  info: IconInfoCircle,
  check: IconCircleCheck,
  warning: IconAlertTriangle,
  setup: IconSettings,
} as const;

const DEFAULT_ICON: Record<NoticeTone, keyof typeof ICONS> = {
  neutral: "info",
  blue: "info",
  green: "check",
  amber: "warning",
  red: "warning",
};

export function Notice({ tone = "neutral", title, children, role, icon, testId }: NoticeProps) {
  const glyph = ICONS[icon ?? DEFAULT_ICON[tone]];
  return (
    <div className={classes.notice} data-tone={tone} role={role} data-testid={testId}>
      <span className={classes.noticeIcon}>
        <Icon icon={glyph} size={20} />
      </span>
      <div className={classes.noticeBody}>
        {title ? <p className={classes.noticeTitle}>{title}</p> : null}
        {children}
      </div>
    </div>
  );
}
