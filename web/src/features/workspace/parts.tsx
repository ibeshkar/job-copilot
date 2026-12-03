// What: the small pieces every part of the job workspace uses: a section with a focusable
//       heading, a notice, a tone badge, and the error shown when a request was refused.
// Why: sections must look alike, a status is always text + icon (never colour alone), and a
//      "busy" answer from the API is not an error — the work that is already running is shown.

"use client";

import { Badge, Title } from "@mantine/core";
import {
  IconAlertTriangle,
  IconCircleCheck,
  IconInfoCircle,
  IconLoader2,
} from "@tabler/icons-react";
import type { ReactNode, Ref } from "react";

import { ErrorAlert, LinkButton } from "@/components";
import { toApiError } from "@/lib/api";

import { explainFailure } from "./errors";
import classes from "./workspace.module.css";

export type Tone = "neutral" | "blue" | "green" | "amber" | "red" | "orange" | "violet";

export interface ToneBadgeProps {
  tone: Tone;
  icon?: ReactNode;
  children: ReactNode;
  /** A stable hook for tests and styling, e.g. the status value. */
  value?: string;
  title?: string;
}

/** A status label in one of the theme's contrast-tested tones, with an icon beside the text. */
export function ToneBadge({ tone, icon, children, value, title }: ToneBadgeProps) {
  return (
    <Badge
      className={classes.badge}
      data-tone={tone}
      data-value={value}
      leftSection={icon}
      title={title}
    >
      {children}
    </Badge>
  );
}

export interface NoticeProps {
  tone?: Exclude<Tone, "violet">;
  title?: string;
  children?: ReactNode;
  /** "status" is announced politely, "alert" at once. Default: not a live region. */
  role?: "status" | "alert";
  icon?: ReactNode;
  testId?: string;
}

function defaultIcon(tone: NoticeProps["tone"]): ReactNode {
  switch (tone) {
    case "green":
      return <IconCircleCheck size={18} aria-hidden="true" />;
    case "amber":
    case "red":
    case "orange":
      return <IconAlertTriangle size={18} aria-hidden="true" />;
    default:
      return <IconInfoCircle size={18} aria-hidden="true" />;
  }
}

/** A message beside the thing it is about. Not for API errors — those use <ErrorAlert>. */
export function Notice({ tone = "neutral", title, children, role, icon, testId }: NoticeProps) {
  return (
    <div className={classes.notice} data-tone={tone} role={role} data-testid={testId}>
      <span className={classes.noticeIcon}>{icon ?? defaultIcon(tone)}</span>
      <div className={classes.noticeBody}>
        {title ? <p className={classes.noticeTitle}>{title}</p> : null}
        {children}
      </div>
    </div>
  );
}

export interface SectionProps {
  /** The id of the heading (also names the section for assistive technology). */
  id: string;
  title: string;
  /** Receives focus when the workflow reaches this section. */
  headingRef?: Ref<HTMLHeadingElement>;
  /** Badges beside the title. */
  meta?: ReactNode;
  intro?: ReactNode;
  children: ReactNode;
}

export function Section({ id, title, headingRef, meta, intro, children }: SectionProps) {
  return (
    <section className={classes.section} aria-labelledby={id} data-section={id}>
      <div className={classes.sectionHeader}>
        <Title order={2} id={id} tabIndex={-1} ref={headingRef} className={classes.sectionTitle}>
          {title}
        </Title>
        {meta}
      </div>
      {intro ? <p className={classes.intro}>{intro}</p> : null}
      {children}
    </section>
  );
}

export interface RequestErrorProps {
  /** What a start request or a save was refused with. Renders nothing for null. */
  error: unknown;
  /** Heading for a real error, e.g. "Couldn't start the fit check". */
  title?: string;
  fieldLabels?: Record<string, string>;
  hideFields?: boolean;
}

/**
 * Shows why a request was refused. Two answers are not errors to the user:
 *   busy             another step is still running — its progress is on the page;
 *   setup_incomplete the profile or the documents are missing — link to where to add them.
 * Everything else goes through <ErrorAlert> with the API's own message.
 */
export function RequestError({ error, title, fieldLabels, hideFields }: RequestErrorProps) {
  if (error === null || error === undefined) return null;
  const apiError = toApiError(error);
  if (apiError.code === "busy") {
    const explanation = explainFailure("busy");
    return (
      <Notice
        tone="blue"
        role="status"
        title={explanation.title}
        icon={<IconLoader2 size={18} aria-hidden="true" />}
        testId="busy-notice"
      >
        <p>{explanation.advice}</p>
      </Notice>
    );
  }
  if (apiError.code === "setup_incomplete") {
    const explanation = explainFailure("setup_incomplete");
    return (
      <Notice tone="amber" role="alert" title={explanation.title} testId="setup-notice">
        <p>{apiError.message}</p>
        <LinkButton href="/welcome" variant="default" size="xs">
          Add your profile and documents
        </LinkButton>
      </Notice>
    );
  }
  return (
    <ErrorAlert error={apiError} title={title} fieldLabels={fieldLabels} hideFields={hideFields} />
  );
}
