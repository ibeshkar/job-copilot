// What: the Inbox list of one tab (All updates / Needs review / Job alerts) beside the open
//       update (SplitView, about 37% / 63%), with a search over the loaded rows and the open
//       update in the address (`?update=message-12`).
// Why: every board change from email, every message waiting for a decision and every
//      imported job alert reads like an inbox, one item at a time. Keeping the open update in
//      the address means a reload or the back button shows the same one. On a wide screen the
//      first update is open until another is chosen; on a narrow one nothing is open until
//      the user picks one.
// Used by: GmailView.tsx (a connected, imported mailbox).

"use client";

import { Button, Skeleton, TextInput } from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { IconSearch } from "@tabler/icons-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { ErrorAlert, Icon, SPLIT_VIEW_QUERY, SplitView } from "@/components";

import { cardsById } from "./timeline";
import { EventCard } from "./EventCard";
import {
  INBOX_TAB_LABELS,
  matchesSearch,
  parseUpdateParam,
  withParam,
  type InboxTab,
} from "./inbox";
import classes from "./inbox.module.css";
import { useBoardCards, useGmailUpdates } from "./queries";
import type { ReviewOutcome } from "./ReviewQueue";
import type { GmailUpdate } from "./types";
import { UpdateRow } from "./UpdateRow";

const EMPTY_TEXT: Record<InboxTab, string> = {
  all: "No updates yet. Emails about your applications show up here after the next sync.",
  review:
    "Nothing needs your review. Messages that could belong to more than one application wait here.",
  alerts:
    "No job-alert emails imported yet. Turn on alert import for a portal under Find jobs → Sources; its listings then arrive with the next sync.",
};

/** Re-render every minute so "10:24" turns into "Yesterday" at midnight. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

export interface InboxViewProps {
  tab: InboxTab;
  /** What the latest import or sync did, in words ("3 cards moved"). */
  lastResult?: string | null;
  onOutcome: (outcome: ReviewOutcome) => void;
}

export function InboxView({ tab, lastResult = null, onOutcome }: InboxViewProps) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const wide = useMediaQuery(SPLIT_VIEW_QUERY, true, { getInitialValueInEffect: false });
  const now = useMinute();
  const [query, setQuery] = useState("");

  const updates = useGmailUpdates(tab, true);
  const board = useBoardCards(true);
  const cards = useMemo(() => [...cardsById(board.data?.columns).values()], [board.data]);
  const items: GmailUpdate[] = useMemo(
    () => updates.data?.pages.flatMap((page) => page.items) ?? [],
    [updates.data],
  );
  const gmailAccount = updates.data?.pages[0]?.gmail_account ?? null;
  const shown = useMemo(() => items.filter((item) => matchesSearch(item, query)), [items, query]);

  const chosen = parseUpdateParam(params.get("update"));
  // A wide screen always shows one: the chosen update, or the first when it is not (or no
  // longer) in this list, e.g. a review item that was just resolved.
  const open = shown.find((item) => item.id === chosen) ?? (wide ? (shown[0] ?? null) : null);

  const choose = useCallback(
    (id: string | null): void => {
      router.replace(withParam(pathname, params, "update", id), { scroll: false });
    },
    [router, pathname, params],
  );

  const list = (
    <>
      <div className={classes.listHead}>
        <TextInput
          aria-label="Search messages"
          placeholder="Search messages"
          leftSection={<Icon icon={IconSearch} size={20} />}
          value={query}
          onChange={(event) => setQuery(event.currentTarget.value)}
          maxLength={100}
          type="search"
        />
        {lastResult ? (
          <p className={classes.lastResult} data-testid="gmail-last-result">
            Latest check: {lastResult}
          </p>
        ) : null}
      </div>

      <ErrorAlert
        error={updates.error}
        title="Couldn't load the Inbox"
        onRetry={() => void updates.refetch()}
        retrying={updates.isFetching}
      />

      {updates.isPending ? (
        <div role="status" aria-label="Loading the Inbox">
          {[0, 1, 2].map((index) => (
            <Skeleton key={index} height={72} mb="sm" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <p className={classes.empty} data-testid="inbox-empty">
          {EMPTY_TEXT[tab]}
        </p>
      ) : shown.length === 0 ? (
        <p className={classes.empty} data-testid="inbox-no-match">
          No loaded update matches “{query.trim()}”.
        </p>
      ) : (
        <ul className={classes.rows} aria-label={INBOX_TAB_LABELS[tab]} data-testid="inbox-rows">
          {shown.map((item) => (
            <li key={item.id}>
              <UpdateRow
                update={item}
                selected={item.id === open?.id}
                href={withParam(pathname, params, "update", item.id)}
                onSelect={choose}
                now={now}
              />
            </li>
          ))}
        </ul>
      )}

      {updates.hasNextPage ? (
        <Button
          variant="default"
          className={classes.more}
          onClick={() => void updates.fetchNextPage()}
          loading={updates.isFetchingNextPage}
        >
          Show older updates
        </Button>
      ) : null}
    </>
  );

  return (
    <SplitView
      list={list}
      listShare={37}
      listLabel={`${INBOX_TAB_LABELS[tab]}: list`}
      detailLabel="Selected update"
      selectedKey={open?.id ?? null}
      onBack={() => choose(null)}
      backLabel="Back to the Inbox"
      detail={
        open ? (
          <EventCard
            key={open.id}
            update={open}
            gmailAccount={gmailAccount}
            cards={cards}
            onOutcome={onOutcome}
            now={now}
          />
        ) : null
      }
      emptyDetail={
        shown.length > 0 ? <p className={classes.empty}>Choose an update to read it here.</p> : null
      }
    />
  );
}
