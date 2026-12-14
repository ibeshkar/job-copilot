// What: "Synced 2 min ago" beside the page title: when Gmail tracking last looked at the
//       mailbox, as a quiet chip that opens the Inbox.
// Why: board moves can come from Gmail, so the board says how fresh that is. Hidden when Gmail
//      isn't connected (nothing to report). Reads the same status the Inbox page uses.
// Used by: BoardView.tsx, src/features/gmail/GmailView.tsx (the Inbox, not as a link).

"use client";

import { VisuallyHidden } from "@mantine/core";
import { IconBrandGmail, IconLoader2 } from "@tabler/icons-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Icon } from "@/components";

import { useGmailStatus } from "../gmail/queries";

import classes from "./board.module.css";
import { formatShortDate } from "./board-model";

/** "just now", "2 min ago", "3 h ago", "on Dec 12". */
export function syncedAgo(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";
  const minutes = Math.floor((now.getTime() - then.getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `on ${formatShortDate(then, now)}`;
}

export interface GmailSyncChipProps {
  /** False on the Inbox itself: the chip only reports, it does not link to its own page. */
  asLink?: boolean;
}

export function GmailSyncChip({ asLink = true }: GmailSyncChipProps) {
  const status = useGmailStatus();
  // Re-render every 30 s so "2 min ago" keeps counting; the time is read at each render.
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTick((tick) => tick + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  const now = new Date();

  const data = status.data;
  if (!data || !data.connected) return null;
  const syncing = data.syncing;
  const last = data.last_success_at;
  const text = syncing ? "Syncing…" : last ? `Synced ${syncedAgo(last, now)}` : "Not synced yet";

  const content = (
    <>
      <span className={classes.syncMark}>
        <Icon icon={syncing ? IconLoader2 : IconBrandGmail} size={20} />
      </span>
      {last && !syncing ? <time dateTime={last}>{text}</time> : <span>{text}</span>}
    </>
  );
  if (!asLink) {
    return (
      <span className={classes.syncChip} data-testid="gmail-sync-chip">
        <VisuallyHidden>Gmail: </VisuallyHidden>
        {content}
      </span>
    );
  }
  return (
    <Link
      href="/gmail"
      className={classes.syncChip}
      data-testid="gmail-sync-chip"
      aria-label={`Gmail: ${text}. Open the Inbox`}
    >
      {content}
    </Link>
  );
}
