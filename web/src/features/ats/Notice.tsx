// What: a boxed note with a title: an explanation, a warning or a confirmation that belongs
//       to one step of the review.
// Why: uses the theme's tone variables (contrast-tested in both colour schemes) and always
//      carries an icon and a title, so its meaning does not depend on colour. Errors from
//      the API are not shown with this: they use <ErrorAlert>.

import { IconAlertTriangle, IconCircleCheck, IconInfoCircle } from "@tabler/icons-react";

import { Icon } from "@/components";
import type { ReactNode } from "react";

import classes from "./ats.module.css";

export type NoticeTone = "neutral" | "amber" | "green";

const ICONS: Record<NoticeTone, ReactNode> = {
  neutral: <Icon icon={IconInfoCircle} size={20} />,
  amber: <Icon icon={IconAlertTriangle} size={20} />,
  green: <Icon icon={IconCircleCheck} size={20} />,
};

export interface NoticeProps {
  title: string;
  children: ReactNode;
  tone?: NoticeTone;
  icon?: ReactNode;
  /** "status" announces the note when it appears; leave unset for static text. */
  role?: "status" | "note";
  "data-testid"?: string;
  "data-stage"?: string;
}

export function Notice({
  title,
  children,
  tone = "neutral",
  icon,
  role = "note",
  ...rest
}: NoticeProps) {
  return (
    <div className={classes.notice} data-tone={tone} role={role} {...rest}>
      <span className={classes.noticeIcon}>{icon ?? ICONS[tone]}</span>
      <div className={classes.noticeBody}>
        <p className={classes.noticeTitle}>{title}</p>
        <div className={classes.noticeText}>{children}</div>
      </div>
    </div>
  );
}
