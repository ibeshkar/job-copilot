// What: the Inbox (Gmail application tracking). It reads the mailbox status and shows the view
//       that state asks for:
//         not connected / disconnected -> explanation, period, consent, Connect
//         not configured               -> "the administrator has not set this up"
//         reconnect needed             -> why, and Reconnect
//         connected, nothing imported  -> period and label, Preview, Import
//         imported (or syncing)        -> the Inbox: Synced chip, Sync now, Settings, tabs
//                                         (All updates / Needs review / Job alerts) and the
//                                         update list beside the open update
//       and, behind "Settings" (`?view=settings`), the connection facts, the demo mailbox,
//       the move timeline and Disconnect / Delete imported data.
// Why: one obvious first action per state, and exactly one filled button per view. The tab,
//      the open update and the settings view are kept in the address.
// Used by: src/app/(app)/gmail/page.tsx.

"use client";

import { Button, Skeleton, Tabs } from "@mantine/core";
import { IconRefresh, IconSettings } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ErrorAlert, Icon, LinkButton, PageHeader, RunProgress, StatusBadge } from "@/components";
import { useAuthStatus, useStartRun } from "@/hooks";
import { api, unwrap } from "@/lib/api";

import { ConsentPanel } from "./ConsentPanel";
import { DataControls, deletedSummary } from "./DataControls";
import { GmailSyncChip } from "../board/GmailSyncChip";

import { FixtureDemo } from "./FixtureDemo";
import { syncSummary } from "./format";
import classes from "./gmail.module.css";
import { INBOX_TABS, INBOX_TAB_LABELS, parseInboxTab, type InboxTab } from "./inbox";
import inbox from "./inbox.module.css";
import { InboxView } from "./InboxView";
import { ImportSetup } from "./ImportSetup";
import { MoveTimeline } from "./MoveTimeline";
import { Notice, type NoticeTone } from "./Notice";
import { refreshGmail, useGmailStatus, useLatestSync } from "./queries";
import type { ReturnOutcome } from "./return-codes";
import { ReturnNotice } from "./ReturnNotice";
import { ReviewQueue } from "./ReviewQueue";
import { connectMode, isImportedState, pageState } from "./state";
import { StatusHeader } from "./StatusHeader";
import type { GmailSyncResult } from "./types";
import { useFollowedRun } from "./useFollowedRun";

export const PAGE_TITLE = "Inbox";
export const PAGE_DESCRIPTION =
  "Keep the board up to date from application emails. Read-only access, and only for the period you choose.";

/** The subject under which this tab remembers the mailbox's import/sync run. */
export const ACTIVITY_RUN_SUBJECT = "gmail:sync";

/** How often the status is asked again while the page is open on an imported mailbox. */
const IDLE_STATUS_POLL_MS = 60_000;

interface PageNotice {
  tone: NoticeTone;
  title?: string;
  text: string;
}

/** The Inbox's settings: connection, demo mailbox, move timeline and data controls. */
export const SETTINGS_HREF = "/gmail?view=settings";

export interface GmailViewProps {
  /** How the Google sign-in ended, read from the page address by the server component. */
  returnOutcome?: ReturnOutcome | null;
}

export function GmailView({ returnOutcome = null }: GmailViewProps) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const settingsView = params.get("view") === "settings";
  const tab = parseInboxTab(params.get("tab"));
  const auth = useAuthStatus();
  const statusQuery = useGmailStatus();
  const status = statusQuery.data;
  const [notice, setNotice] = useState<PageNotice | null>(null);
  // The outcome is read once; cleaning the address must not make the message disappear.
  const [outcome] = useState<ReturnOutcome | null>(returnOutcome);

  const connected = status?.state === "connected";
  const hasMailboxData = Boolean(status && (status.imported || status.has_imported_data));

  const latest = useLatestSync(connected);
  const activity = useFollowedRun<GmailSyncResult>(connected ? ACTIVITY_RUN_SUBJECT : null, {
    initialRun: latest.data?.run,
    onSettled: () => refreshGmail(queryClient),
  });
  const syncStarter = useStartRun<void, GmailSyncResult>({
    start: async (_variables, context) =>
      unwrap(await api.POST("/api/v1/gmail/sync", { params: { header: context.headers } })),
    onStarted: activity.track,
  });
  const importStarter = useStartRun<{ createCards: boolean }, GmailSyncResult>({
    start: async ({ createCards }, context) =>
      unwrap(
        await api.POST("/api/v1/gmail/import", {
          params: { header: context.headers },
          body: { create_cards: createCards },
        }),
      ),
    onStarted: activity.track,
  });

  // A sync that ran elsewhere (the background one, another tab) shows up as a new
  // `last_sync_at`: then the queue, the timeline and the board are read again.
  const lastSyncAt = status?.last_sync_at ?? null;
  const seenSyncAt = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (status === undefined) return;
    const previous = seenSyncAt.current;
    seenSyncAt.current = lastSyncAt;
    if (previous !== undefined && previous !== lastSyncAt) refreshGmail(queryClient);
  }, [status, lastSyncAt, queryClient]);

  const imported = Boolean(connected && status?.imported);
  const { refetch: refetchStatus } = statusQuery;
  useEffect(() => {
    if (!imported) return;
    const timer = window.setInterval(() => void refetchStatus(), IDLE_STATUS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [imported, refetchStatus]);

  // "?sync=1" (the search palette's "Sync Gmail"): one sync once the mailbox is known to be
  // imported, then the parameter is dropped so a reload doesn't sync again. Any other state
  // just shows its page (connect, reconnect, import).
  const syncRequested = params.get("sync") === "1";
  const handledSyncRequest = useRef(false);
  const offlineFlag = auth.data?.offline_mode;
  const { start: startSyncRun } = syncStarter;
  useEffect(() => {
    if (!syncRequested || status === undefined || handledSyncRequest.current) return;
    handledSyncRequest.current = true;
    const ready = isImportedState(pageState(status, offlineFlag ?? status.offline_mode));
    if (ready && !status.syncing && !activity.isActive) startSyncRun();
    const query = new URLSearchParams(params.toString());
    query.delete("sync");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  }, [
    syncRequested,
    status,
    offlineFlag,
    activity.isActive,
    startSyncRun,
    params,
    pathname,
    router,
  ]);

  if (status === undefined) {
    return (
      <>
        <PageHeader title={PAGE_TITLE} description={PAGE_DESCRIPTION} />
        {statusQuery.error ? (
          <ErrorAlert
            error={statusQuery.error}
            title="Couldn't load the Gmail connection"
            onRetry={() => void statusQuery.refetch()}
            retrying={statusQuery.isFetching}
          />
        ) : (
          <div role="status" aria-label="Loading the Gmail connection">
            <Skeleton height={24} width="30%" mb="md" />
            <Skeleton height={160} />
          </div>
        )}
      </>
    );
  }

  const offlineMode = auth.data?.offline_mode ?? status.offline_mode;
  const state = pageState(status, offlineMode);
  const mode = connectMode(status, offlineMode);
  const showsSync = isImportedState(state);
  const syncing = showsSync && (status.syncing || activity.isActive);
  const syncBusy = syncing || syncStarter.isStarting;
  const startSync = (): void => {
    if (!showsSync || syncBusy) return;
    setNotice(null);
    syncStarter.start();
  };
  const startImport = (options: { createCards: boolean }): void => {
    setNotice(null);
    importStarter.start(options);
  };
  const activityTitle =
    activity.run?.kind === "gmail_import" ? "Importing your applications" : "Checking for new mail";
  const origin = status.data_origin ?? (offlineMode ? "fixture" : null);

  const syncButton = (
    <Button
      variant="default"
      leftSection={<Icon icon={IconRefresh} size={20} />}
      onClick={startSync}
      loading={syncStarter.isStarting}
      disabled={syncing}
    >
      Sync now
    </Button>
  );
  const progress = (
    <>
      <ErrorAlert
        error={syncStarter.error}
        title="Couldn't start the sync"
        onRetry={startSync}
        retrying={syncStarter.isStarting}
      />
      <RunProgress
        run={activity.run}
        title={activityTitle}
        headingLevel={3}
        pollError={activity.pollError}
        onRetry={startSync}
        retrying={syncStarter.isStarting}
        hideWhenSucceeded
      />
    </>
  );
  const notices = (
    <>
      <ReturnNotice outcome={outcome} connected={status.connected} />
      {notice ? (
        <Notice tone={notice.tone} role="status" title={notice.title} testId="gmail-notice">
          <p>{notice.text}</p>
        </Notice>
      ) : null}
    </>
  );
  const dataControls = (
    <DataControls
      status={status}
      onDisconnected={(result) => {
        activity.clear();
        syncStarter.reset();
        importStarter.reset();
        setNotice({
          tone: result.revoked === false ? "amber" : "green",
          title: "Gmail was disconnected",
          text: result.data_deleted
            ? `${result.message} ${deletedSummary(result.data_deleted)}`
            : result.message,
        });
        if (settingsView) router.replace(pathname, { scroll: false });
      }}
      onDataDeleted={(result) => {
        activity.clear();
        setNotice({
          tone: "green",
          title: "Imported data was deleted",
          text: deletedSummary(result),
        });
      }}
    />
  );
  const lastResult = latest.data?.result ?? null;

  // ---- The Inbox: a connected, imported mailbox -------------------------------------------
  if (showsSync && !settingsView) {
    const changeTab = (next: string | null): void => {
      const value: InboxTab = parseInboxTab(next);
      // The open update belongs to one tab.
      const query = new URLSearchParams(params.toString());
      query.delete("update");
      if (value === "all") query.delete("tab");
      else query.set("tab", value);
      const text = query.toString();
      setNotice(null);
      router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
    };
    return (
      // A workspace page: it fills the window and its list and open update scroll on their
      // own (data-fill-viewport / data-fill, see shell.module.css).
      <Tabs
        value={tab}
        onChange={changeTab}
        keepMounted={false}
        data-fill-viewport
        className={inbox.page}
        data-testid="gmail-page"
        data-state={state}
        data-view="inbox"
      >
        <PageHeader
          title={PAGE_TITLE}
          meta={origin === "fixture" ? <StatusBadge kind="origin" value={origin} /> : null}
          secondaryActions={
            <>
              <GmailSyncChip asLink={false} />
              <LinkButton
                href={SETTINGS_HREF}
                variant="subtle"
                leftSection={<Icon icon={IconSettings} size={20} />}
              >
                Settings
              </LinkButton>
            </>
          }
          action={syncButton}
          tabs={
            <Tabs.List aria-label="Inbox views" className={inbox.tabsList}>
              {INBOX_TABS.map((value) => (
                <Tabs.Tab
                  key={value}
                  value={value}
                  rightSection={
                    value === "review" && status.review_open > 0 ? (
                      <span className={inbox.tabCount} data-testid="inbox-review-count">
                        {" "}
                        {status.review_open}
                      </span>
                    ) : null
                  }
                  aria-label={
                    value === "review"
                      ? `${INBOX_TAB_LABELS[value]}: ${status.review_open} waiting`
                      : undefined
                  }
                >
                  {INBOX_TAB_LABELS[value]}
                </Tabs.Tab>
              ))}
            </Tabs.List>
          }
        />
        <div className={inbox.top}>
          {notices}
          {progress}
          {status.last_error ? (
            <Notice
              tone="red"
              role="alert"
              title="The last sync had a problem"
              testId="gmail-last-error"
            >
              <p>{status.last_error.message} Nothing already imported was lost.</p>
              <Button variant="default" size="xs" onClick={startSync} disabled={syncBusy}>
                Try the sync again
              </Button>
            </Notice>
          ) : null}
        </div>
        {INBOX_TABS.map((value) => (
          <Tabs.Panel key={value} value={value} data-fill>
            <InboxView
              tab={value}
              lastResult={lastResult?.message ? syncSummary(lastResult) : null}
              onOutcome={(result) => setNotice({ tone: result.tone, text: result.text })}
            />
          </Tabs.Panel>
        ))}
      </Tabs>
    );
  }

  // ---- Settings of an imported mailbox ---------------------------------------------------
  if (showsSync) {
    return (
      <>
        <PageHeader
          title="Inbox settings"
          breadcrumbs={[{ label: PAGE_TITLE, href: "/gmail" }, { label: "Settings" }]}
          meta={origin ? <StatusBadge kind="origin" value={origin} /> : null}
          action={syncButton}
        />
        <div
          className={classes.page}
          data-testid="gmail-page"
          data-state={state}
          data-view="settings"
        >
          {notices}
          <StatusHeader
            status={status}
            syncing={syncing}
            lastResult={lastResult}
            onSync={startSync}
            syncDisabled={syncBusy}
          >
            {progress}
          </StatusHeader>
          {offlineMode && status.data_origin === "fixture" && status.fixture ? (
            <FixtureDemo fixture={status.fixture} disabled={syncBusy} />
          ) : null}
          <MoveTimeline enabled />
          {dataControls}
        </div>
      </>
    );
  }

  // ---- Not connected, being set up, or needing to reconnect ------------------------------
  return (
    <>
      <PageHeader
        title={PAGE_TITLE}
        description={PAGE_DESCRIPTION}
        meta={
          <>
            {origin ? <StatusBadge kind="origin" value={origin} /> : null}
            {hasMailboxData && status.review_open > 0 ? (
              <a
                href="#review"
                aria-label={`${status.review_open} to review: go to the review queue`}
              >
                <StatusBadge
                  kind="workflow"
                  value="needs_review"
                  label={`${status.review_open} to review`}
                />
              </a>
            ) : null}
          </>
        }
      />

      <div className={classes.page} data-testid="gmail-page" data-state={state}>
        {notices}

        {state === "not_connected" || state === "disconnected" || state === "not_configured" ? (
          <>
            <p className={classes.plain} data-testid="gmail-not-connected">
              <strong>Gmail is not connected.</strong>{" "}
              {state === "disconnected"
                ? "The earlier connection was ended; nothing is read from the mailbox and no sync is scheduled."
                : "Connect a mailbox to find past applications and to move cards when a receipt, an interview invitation, an offer or a rejection arrives."}
            </p>
            <ConsentPanel
              status={status}
              mode={mode}
              onRecheck={() => void statusQuery.refetch()}
              rechecking={statusQuery.isFetching}
            />
          </>
        ) : null}

        {state === "reconnect_needed" ? (
          <>
            <Notice
              tone="amber"
              role="alert"
              title="Gmail needs to be reconnected"
              testId="gmail-reconnect-needed"
            >
              <p>
                Google no longer accepts the saved access (it was removed in your Google account, it
                expired, or the password changed). The scheduled sync has stopped. Your cards and
                what was imported are kept, and syncing continues where it stopped after you
                reconnect the same mailbox.
              </p>
            </Notice>
            <ConsentPanel
              status={status}
              mode={mode}
              purpose="reconnect"
              onRecheck={() => void statusQuery.refetch()}
              rechecking={statusQuery.isFetching}
            />
            <StatusHeader status={status} syncing={false} lastResult={null} />
          </>
        ) : null}

        {state === "connected_not_imported" ? (
          <>
            <StatusHeader status={status} syncing={false} lastResult={null} />
            <ImportSetup
              status={status}
              activity={activity}
              onImport={startImport}
              importStarting={importStarter.isStarting}
              importError={importStarter.error}
            />
          </>
        ) : null}

        {hasMailboxData ? (
          <>
            <ReviewQueue enabled />
            <MoveTimeline enabled />
          </>
        ) : null}

        {dataControls}
      </div>
    </>
  );
}
