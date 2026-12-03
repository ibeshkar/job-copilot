// What: what a page or a list shows when there is nothing in it yet.
// Why: an empty screen must say what belongs here and offer the next step — a title, one
//      sentence, one primary action.

import { Title } from "@mantine/core";
import type { ReactNode } from "react";

import classes from "./EmptyState.module.css";

export interface EmptyStateProps {
  title: string;
  /** One sentence: what will appear here and how to get it. */
  description: string;
  /** The primary action (a filled Button or <LinkButton>). */
  action?: ReactNode;
  /** An optional quieter action (`variant="default"` or `"subtle"`). */
  secondaryAction?: ReactNode;
  /** A decorative icon; it is hidden from screen readers. */
  icon?: ReactNode;
  /** Heading level of the title. Default 2 (directly under the page's h1). */
  headingLevel?: 2 | 3 | 4;
}

export function EmptyState({
  title,
  description,
  action,
  secondaryAction,
  icon,
  headingLevel = 2,
}: EmptyStateProps) {
  return (
    <section className={classes.root} data-testid="empty-state">
      {icon ? (
        <span className={classes.icon} aria-hidden="true">
          {icon}
        </span>
      ) : null}
      <Title order={headingLevel} size="h3" className={classes.title}>
        {title}
      </Title>
      <p className={classes.description}>{description}</p>
      {action || secondaryAction ? (
        <div className={classes.actions}>
          {action}
          {secondaryAction}
        </div>
      ) : null}
    </section>
  );
}
