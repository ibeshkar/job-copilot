// What: the header bell: an unread count badge and a popover with the newest notifications
//       (icon or logo, text, time, link), "View all" to Overview → Recent changes.
// Why: what changed without the user's own action (a card moved by an email or from Find
//      jobs, an email to decide, an interview in the next 48 hours, a failed run, new saved-
//      search results) in one place. Opening the popover marks what it shows as seen; the
//      dots stay until it closes, so the user still sees which ones were new. Keyboard: the
//      button opens it, focus moves inside and is trapped, Escape closes it and focus returns.
// Used by: src/components/shell/AppShellLayout.tsx.

"use client";

import { ActionIcon, Popover, Skeleton, VisuallyHidden } from "@mantine/core";
import { IconBell } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { CompanyLogo, ErrorAlert, Icon, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import { agoText } from "../overview/model";
import {
  fetchNotifications,
  markNotificationsSeen,
  notificationKeys,
  type NotificationFeed,
  type NotificationItem,
} from "./api";
import {
  badgeText,
  bellLabel,
  FALLBACK_ICON,
  NOTIFICATION_ICONS,
  notificationHref,
  notificationLine,
  VIEW_ALL_HREF,
} from "./model";
import classes from "./notifications.module.css";

const POLL_MS = 60_000;
const HEADING_ID = "notifications-heading";

function Row({ item, now, onOpen }: { item: NotificationItem; now: Date; onOpen: () => void }) {
  const { lead, text, detail } = notificationLine(item, now);
  return (
    <li>
      <Link
        href={notificationHref(item)}
        className={classes.row}
        onClick={onOpen}
        data-unread={item.unread || undefined}
        data-kind={item.kind}
      >
        {item.job ? (
          <CompanyLogo name={item.job.company} domain={item.job.company_domain} size={32} />
        ) : (
          <span className={classes.icon} data-kind={item.kind}>
            <Icon icon={NOTIFICATION_ICONS[item.kind] ?? FALLBACK_ICON} size={16} />
          </span>
        )}
        <span className={classes.body}>
          <span className={classes.text}>
            {item.unread ? <VisuallyHidden>Unread: </VisuallyHidden> : null}
            {lead ? (
              <>
                <UntrustedText as="span" text={lead} preserveLineBreaks={false} />
                {`: ${text}`}
              </>
            ) : (
              text
            )}
          </span>
          <span className={classes.meta}>
            {detail ? (
              <>
                <UntrustedText as="span" text={detail} preserveLineBreaks={false} />
                {" · "}
              </>
            ) : null}
            <time dateTime={item.at}>{agoText(item.at, now)}</time>
          </span>
        </span>
        {item.unread ? <span className={classes.dot} aria-hidden /> : null}
      </Link>
    </li>
  );
}

export function NotificationBell() {
  const queryClient = useQueryClient();
  const [opened, setOpened] = useState(false);
  // What the popover shows while it is open: the list as it was when it opened, so the
  // unread dots stay visible after the server has marked them seen.
  const [shown, setShown] = useState<NotificationFeed | null>(null);

  const feed = useQuery<NotificationFeed, ApiError>({
    queryKey: notificationKeys.feed,
    queryFn: ({ signal }) => fetchNotifications(signal),
    refetchInterval: POLL_MS,
  });
  const seen = useMutation<{ unread_count: number }, ApiError, string | null>({
    mutationFn: (until) => markNotificationsSeen(until),
    onSuccess: (result) => {
      queryClient.setQueryData<NotificationFeed>(notificationKeys.feed, (current) =>
        current
          ? {
              ...current,
              unread_count: result.unread_count,
              items: current.items.map((item) => ({ ...item, unread: false })),
            }
          : current,
      );
    },
  });

  const unread = feed.data?.unread_count ?? 0;
  const list = shown ?? feed.data ?? null;
  const now = new Date();

  // Whether this opening has already marked the list seen: the list may arrive only after the
  // bell was opened (a slow first load), and it must still be marked then, once.
  const marked = useRef(false);
  const markSeen = seen.mutate;
  const open = (): void => {
    setShown(feed.data ?? null);
    setOpened(true);
    marked.current = false;
  };
  useEffect(() => {
    if (!opened || marked.current || !feed.data) return;
    marked.current = true;
    if (feed.data.unread_count > 0) markSeen(feed.data.items[0]?.at ?? null);
  }, [opened, feed.data, markSeen]);
  const close = (): void => {
    setOpened(false);
    setShown(null);
  };

  return (
    <Popover
      opened={opened}
      onDismiss={close}
      position="bottom-end"
      width={380}
      shadow="md"
      trapFocus
      returnFocus
      withinPortal
    >
      <Popover.Target>
        <ActionIcon
          variant="subtle"
          color="gray"
          size="lg"
          className={classes.bell}
          onClick={() => (opened ? close() : open())}
          aria-label={bellLabel(unread)}
          aria-haspopup="dialog"
          aria-expanded={opened}
          data-testid="header-notifications"
        >
          <Icon icon={IconBell} size={20} />
          {unread > 0 ? (
            <span className={classes.badge} aria-hidden data-numeric>
              {badgeText(unread)}
            </span>
          ) : null}
        </ActionIcon>
      </Popover.Target>
      <Popover.Dropdown
        className={classes.dropdown}
        role="dialog"
        aria-labelledby={HEADING_ID}
        data-testid="notifications-panel"
      >
        <div className={classes.head}>
          <h2 id={HEADING_ID} className={classes.heading}>
            Notifications
          </h2>
          <Link href={VIEW_ALL_HREF} className={classes.viewAll} onClick={close}>
            View all
          </Link>
        </div>
        {feed.error && !list ? (
          <ErrorAlert
            error={feed.error}
            title="Couldn't load notifications"
            onRetry={() => void feed.refetch()}
            retrying={feed.isFetching}
          />
        ) : !list ? (
          <div role="status" aria-label="Loading notifications" className={classes.loading}>
            <Skeleton height={40} mb="xs" />
            <Skeleton height={40} />
          </div>
        ) : list.items.length ? (
          <ul className={classes.list} aria-labelledby={HEADING_ID}>
            {list.items.map((item) => (
              <Row key={item.id} item={item} now={now} onOpen={close} />
            ))}
          </ul>
        ) : (
          <p className={classes.empty}>
            Nothing new. Cards moved by an email or from Find jobs, emails to decide, interviews in
            the next two days and failed tasks show up here.
          </p>
        )}
      </Popover.Dropdown>
    </Popover>
  );
}
