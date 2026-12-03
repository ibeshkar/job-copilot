// What: the facts about the connected mailbox: masked account, data origin, period, the last
//       successful sync, the next scheduled one, whether a sync is running, and the last
//       problem with its way out.
// Why: "is it working, and when did it last look?" must be answerable at a glance.
// Used by: GmailView.tsx (imported, syncing, reconnect needed).

import { Button, Loader, Title } from "@mantine/core";
import type { ReactNode } from "react";

import { StatusBadge, UntrustedText } from "@/components";

import { formatDateTime, syncSummary, windowText } from "./format";
import classes from "./gmail.module.css";
import { Notice } from "./Notice";
import type { GmailStatus, GmailSyncResult } from "./types";

function Fact({ term, children, testId }: { term: string; children: ReactNode; testId?: string }) {
  return (
    <div className={classes.fact}>
      <dt>{term}</dt>
      <dd data-testid={testId}>{children}</dd>
    </div>
  );
}

function Moment({ iso, fallback }: { iso: string | null | undefined; fallback: string }) {
  if (!iso) return <>{fallback}</>;
  return <time dateTime={iso}>{formatDateTime(iso)}</time>;
}

export interface StatusHeaderProps {
  status: GmailStatus;
  /** True while a sync runs (this tab's run, another tab's, or the background one). */
  syncing: boolean;
  /** What the latest import or sync did. */
  lastResult?: GmailSyncResult | null;
  /** Starts a sync; omit where syncing is not possible (reconnect needed). */
  onSync?: () => void;
  syncDisabled?: boolean;
  /** Progress of the running or failed run, shown under the facts. */
  children?: ReactNode;
}

export function StatusHeader({
  status,
  syncing,
  lastResult,
  onSync,
  syncDisabled = false,
  children,
}: StatusHeaderProps) {
  const scheduled = status.next_sync_at;
  return (
    <section className={classes.section} aria-labelledby="gmail-connection-title">
      <div className={classes.sectionHeader}>
        <Title order={2} size="h3" id="gmail-connection-title" className={classes.sectionTitle}>
          Connection
        </Title>
        {syncing ? (
          <p className={classes.busy} role="status" data-testid="gmail-syncing">
            <Loader size="xs" aria-hidden="true" />
            Syncing…
          </p>
        ) : null}
      </div>

      <div className={classes.panel}>
        <dl className={classes.facts}>
          <Fact term="Mailbox" testId="gmail-account">
            {status.email_masked ? (
              <UntrustedText as="span" text={status.email_masked} preserveLineBreaks={false} />
            ) : (
              "Unknown"
            )}
            {status.data_origin ? (
              <StatusBadge kind="origin" value={status.data_origin} size="sm" />
            ) : null}
          </Fact>
          <Fact term="Access">Read-only. The app cannot send, delete or change mail.</Fact>
          <Fact term="Period">
            {windowText(status.window_after, status.window_before)}
            {status.label_name ? (
              <>
                {" · label "}
                <UntrustedText as="span" text={status.label_name} preserveLineBreaks={false} />
              </>
            ) : null}
          </Fact>
          <Fact term="Last successful sync" testId="gmail-last-success">
            <Moment iso={status.last_success_at} fallback="Not yet" />
          </Fact>
          <Fact term="Next scheduled sync" testId="gmail-next-sync">
            {scheduled ? (
              <>
                <Moment iso={scheduled} fallback="" /> (every {status.sync_interval_minutes}{" "}
                minutes)
              </>
            ) : (
              "None scheduled"
            )}
          </Fact>
          <Fact term="Kept about your mail">
            {status.evidence_count} {status.evidence_count === 1 ? "message" : "messages"} (headers
            and matched words, no message text)
          </Fact>
        </dl>

        {lastResult?.message ? (
          <p className={classes.plain} data-testid="gmail-last-result">
            <strong>Latest check:</strong> {syncSummary(lastResult)}
          </p>
        ) : null}

        {status.last_error ? (
          <Notice
            tone="red"
            role="alert"
            title="The last sync had a problem"
            testId="gmail-last-error"
          >
            <p>{status.last_error.message}</p>
            {status.last_error.at ? (
              <p>
                <time dateTime={status.last_error.at}>{formatDateTime(status.last_error.at)}</time>.
                Nothing already imported was lost.
              </p>
            ) : null}
            {onSync ? (
              <Button variant="default" size="xs" onClick={onSync} disabled={syncDisabled}>
                Try the sync again
              </Button>
            ) : null}
          </Notice>
        ) : null}

        {children}
      </div>
    </section>
  );
}
