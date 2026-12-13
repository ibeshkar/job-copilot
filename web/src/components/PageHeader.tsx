// What: the top of every page: the 40 px <h1>, an optional subtitle, one action area on the
//       right, and an optional row of tabs underneath.
// Why: a consistent place for the page title and for THE primary action of the view. Pass at
//      most one filled button as `action`; everything else goes to `secondaryActions` as
//      `variant="default"` (outlined) or `variant="subtle"` buttons. Nested pages pass their
//      `breadcrumbs`, which the shell shows in the header (top-level pages have none).

import { Title } from "@mantine/core";
import type { ReactNode } from "react";

import classes from "./PageHeader.module.css";
import { BreadcrumbTrail, type Crumb } from "./shell/breadcrumbs";

export interface PageHeaderProps {
  /** The page's <h1>. On a top-level page, keep it equal to the navigation label. */
  title: string;
  /** A short line under the title: what this page is for. */
  description?: ReactNode;
  /** The single primary action of this view (a filled Button). */
  action?: ReactNode;
  /** Less important actions, shown before the primary one in the same area. */
  secondaryActions?: ReactNode;
  /** Shown beside the title, e.g. <StatusBadge> or a "Saved searches" button. */
  meta?: ReactNode;
  /** A tabs row under the title (a <Tabs.List> inside the page's <Tabs>). */
  tabs?: ReactNode;
  /** Where a nested page sits, e.g. [{ label: "Applications", href: "/board" }, { label: title }]. */
  breadcrumbs?: readonly Crumb[];
}

export function PageHeader({
  title,
  description,
  action,
  secondaryActions,
  meta,
  tabs,
  breadcrumbs,
}: PageHeaderProps) {
  return (
    <header className={classes.header} data-with-tabs={tabs ? true : undefined}>
      {breadcrumbs ? <BreadcrumbTrail trail={breadcrumbs} /> : null}
      <div className={classes.top}>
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
      </div>
      {tabs ? <div className={classes.tabs}>{tabs}</div> : null}
    </header>
  );
}
