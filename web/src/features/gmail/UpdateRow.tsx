// What: one row of the Inbox list: logo, who it is from, a short type line, the time and a
//       status chip ("Board updated", "Needs review", "Job alert", …).
// Why: the list is for scanning; the detail pane beside it shows the rest. The whole row
//      selects the update; the name is a real link (`?update=message-12`) so it works with the
//      keyboard, in a new tab and for screen readers, and it is the focus target when the
//      narrow view returns to the list. Everything shown comes from email: plain text only.
// Used by: InboxView.tsx.

"use client";

import { IconAlertCircle, IconBell, IconCheck, IconLink, IconRotate } from "@tabler/icons-react";
import Link from "next/link";
import { useId, type MouseEvent } from "react";

import { CompanyLogo, Icon, UntrustedText } from "@/components";

import { formatDateTime } from "./format";
import { STATE_CHIPS, rowTime, updateLogoDomain, updateName, updateTypeLine } from "./inbox";
import classes from "./inbox.module.css";
import type { GmailUpdate } from "./types";

const CHIP_ICONS: Record<GmailUpdate["state"], typeof IconCheck | null> = {
  board_updated: IconCheck,
  needs_review: IconAlertCircle,
  job_alert: IconBell,
  linked: IconLink,
  dismissed: null,
  undone: IconRotate,
};

export function StateChip({ state }: { state: GmailUpdate["state"] }) {
  const chip = STATE_CHIPS[state];
  const icon = CHIP_ICONS[state];
  return (
    <span className={classes.chip} data-tone={chip.tone} data-state={state}>
      {icon ? <Icon icon={icon} size={16} /> : null}
      {chip.label}
    </span>
  );
}

export interface UpdateRowProps {
  update: GmailUpdate;
  selected: boolean;
  href: string;
  onSelect: (id: string) => void;
  now: Date;
}

export function UpdateRow({ update, selected, href, onSelect, now }: UpdateRowProps) {
  const nameId = useId();
  const name = updateName(update);

  const select = (event: MouseEvent): void => {
    // A modified click opens the link in a new tab, as links do.
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    onSelect(update.id);
  };

  return (
    <article
      className={classes.row}
      aria-labelledby={nameId}
      data-selected={selected || undefined}
      data-testid="inbox-row"
      data-update-id={update.id}
      data-message-id={update.message?.message_id}
      onClick={(event) => {
        if ((event.target as HTMLElement).closest("a, button")) return;
        onSelect(update.id);
      }}
    >
      <CompanyLogo name={name} domain={updateLogoDomain(update)} size={40} />
      <div className={classes.rowText}>
        <h3 className={classes.rowName} id={nameId}>
          <Link
            href={href}
            onClick={select}
            className={classes.rowLink}
            aria-current={selected ? "true" : undefined}
            data-split-key={update.id}
          >
            <UntrustedText as="span" text={name} preserveLineBreaks={false} />
          </Link>
        </h3>
        <p className={classes.rowType}>
          <UntrustedText as="span" text={updateTypeLine(update)} preserveLineBreaks={false} />
        </p>
        <StateChip state={update.state} />
      </div>
      <time className={classes.rowTime} dateTime={update.date} title={formatDateTime(update.date)}>
        {rowTime(update.date, now)}
      </time>
    </article>
  );
}
