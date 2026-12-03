// What: the top of every page: the <h1>, one line of explanation, and the action slots.
// Why: a consistent place for the page title and for THE primary action of the view. Pass at
//      most one filled button as `action`; everything else goes to `secondaryActions` as
//      `variant="default"` or `variant="subtle"` buttons.

import { Title } from "@mantine/core";
import type { ReactNode } from "react";

import classes from "./PageHeader.module.css";

export interface PageHeaderProps {
  /** The page's <h1>. Keep it equal to the navigation label. */
  title: string;
  /** One or two sentences: what this page is for. */
  description?: ReactNode;
  /** The single primary action of this view (a filled Button). */
  action?: ReactNode;
  /** Less important actions, shown before the primary one. */
  secondaryActions?: ReactNode;
  /** Badges shown beside the title, e.g. <StatusBadge>. */
  meta?: ReactNode;
}

export function PageHeader({
  title,
  description,
  action,
  secondaryActions,
  meta,
}: PageHeaderProps) {
  return (
    <header className={classes.header}>
      <div className={classes.text}>
        <div className={classes.titleRow}>
          <Title order={1} className={classes.title}>
            {title}
          </Title>
          {meta}
        </div>
        {description ? <p className={classes.description}>{description}</p> : null}
      </div>
      {action || secondaryActions ? (
        <div className={classes.actions}>
          {secondaryActions}
          {action}
        </div>
      ) : null}
    </header>
  );
}
