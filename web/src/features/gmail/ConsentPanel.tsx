// What: what the user reads and decides before a mailbox is connected (or reconnected):
//       the exact access, what is read, what is stored, what never happens, how mail is
//       processed, and the period that will be searched. A checkbox gates the one primary
//       action.
// Why: consent has to come before the connection and has to be about the period that is
//      shown. Every sentence of the explanation comes from GET /gmail/consent-info; changing
//      the period fetches the explanation for that period and clears the checkbox.
// Used by: GmailView.tsx (not connected, disconnected, reconnect needed).

"use client";

import { Button, Checkbox, Skeleton, Title } from "@mantine/core";
import { useId, useState } from "react";

import { ErrorAlert, StatusBadge } from "@/components";

import classes from "./gmail.module.css";
import { googleSignInUrl, leaveForGoogle } from "./navigation";
import { Notice } from "./Notice";
import { useConnectFixture, useConsentInfo, useStartOAuth } from "./queries";
import { SetupNeeded } from "./SetupNeeded";
import { isSetupErrorCode, type ConnectMode } from "./state";
import type { GmailConsentInfo, GmailStatus, SyncWindow } from "./types";
import { WindowFields } from "./WindowFields";

export interface ConsentPanelProps {
  status: GmailStatus;
  mode: ConnectMode;
  /** "reconnect": the mailbox was connected before; its period is the starting point. */
  purpose?: "connect" | "reconnect";
  onRecheck: () => void;
  rechecking?: boolean;
}

const DEFAULT_WINDOW: SyncWindow = { after: "", before: "" };

function actionLabel(mode: ConnectMode, purpose: "connect" | "reconnect"): string {
  if (mode === "fixture") {
    return purpose === "reconnect"
      ? "Reconnect the sample mailbox (fixture data)"
      : "Connect the sample mailbox (fixture data)";
  }
  return purpose === "reconnect" ? "Reconnect Gmail" : "Connect Gmail";
}

function Explanation({ info }: { info: GmailConsentInfo }) {
  return (
    <div className={classes.explain}>
      <div className={classes.explainBlock}>
        <Title order={3} size="h5" className={classes.subTitle}>
          What is read
        </Title>
        <ul>
          {info.what_is_read.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>
      <div className={classes.explainBlock}>
        <Title order={3} size="h5" className={classes.subTitle}>
          What is stored
        </Title>
        <ul>
          {info.what_is_stored.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>
      <div className={classes.explainBlock}>
        <Title order={3} size="h5" className={classes.subTitle}>
          What never happens
        </Title>
        <ul>
          {info.what_never_happens.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>
      <div className={classes.explainBlock}>
        <Title order={3} size="h5" className={classes.subTitle}>
          How mail is processed
        </Title>
        <p className={classes.plain}>{info.processing}</p>
        <Title order={3} size="h5" className={classes.subTitle}>
          Disconnecting
        </Title>
        <p className={classes.plain}>{info.how_to_disconnect}</p>
      </div>
    </div>
  );
}

export function ConsentPanel({
  status,
  mode,
  purpose = "connect",
  onRecheck,
  rechecking = false,
}: ConsentPanelProps) {
  const [period, setPeriod] = useState<SyncWindow>(() =>
    purpose === "reconnect"
      ? { after: status.window_after ?? "", before: status.window_before ?? "" }
      : DEFAULT_WINDOW,
  );
  const [acknowledged, setAcknowledged] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [badAddress, setBadAddress] = useState(false);
  const hintId = useId();
  const windowTextId = useId();

  // The explanation itself does not depend on the period; the default answer keeps it on
  // screen while (or if) the answer for the chosen period is not available.
  const base = useConsentInfo(DEFAULT_WINDOW);
  const selected = useConsentInfo(period);
  const selectedInfo = selected.data && !selected.isPlaceholderData ? selected.data : null;
  const info = selectedInfo ?? selected.data ?? base.data ?? null;

  const connectFixture = useConnectFixture();
  const startOAuth = useStartOAuth();
  const connecting = connectFixture.isPending || startOAuth.isPending || leaving;
  const connectError = connectFixture.error ?? startOAuth.error ?? null;
  const setupError = connectError !== null && isSetupErrorCode(connectError.code);

  const fieldErrors = {
    after: selected.error?.fields.window_after ?? connectError?.fields.window_after,
    before: selected.error?.fields.window_before ?? connectError?.fields.window_before,
  };
  const periodProblem =
    selected.error !== null && !fieldErrors.after && !fieldErrors.before ? selected.error : null;

  const changeWindow = (next: SyncWindow): void => {
    setPeriod(next);
    // The confirmation was about the period shown before.
    setAcknowledged(false);
    connectFixture.reset();
    startOAuth.reset();
    setBadAddress(false);
  };

  const connect = (): void => {
    if (!acknowledged || selectedInfo === null || connecting) return;
    const chosen: SyncWindow = {
      after: selectedInfo.window_after,
      before: selectedInfo.window_before ?? "",
    };
    setBadAddress(false);
    if (mode === "fixture") {
      connectFixture.mutate(chosen);
      return;
    }
    startOAuth.mutate(chosen, {
      onSuccess: (answer) => {
        const url = googleSignInUrl(answer.authorization_url);
        if (url === null) {
          setBadAddress(true);
          return;
        }
        setLeaving(true);
        leaveForGoogle(url);
      },
    });
  };

  if (info === null) {
    if (base.error) {
      return (
        <ErrorAlert
          error={base.error}
          title="Couldn't load the explanation"
          onRetry={() => void base.refetch()}
          retrying={base.isFetching}
        />
      );
    }
    return (
      <div role="status" aria-label="Loading the explanation">
        <Skeleton height={20} width="40%" mb="sm" />
        <Skeleton height={120} />
      </div>
    );
  }

  const canConnect = mode !== "unavailable" && !setupError;
  const ready = acknowledged && selectedInfo !== null;

  return (
    <section className={classes.section} aria-labelledby={`${hintId}-title`}>
      <div className={classes.sectionHeader}>
        <Title order={2} size="h3" id={`${hintId}-title`} className={classes.sectionTitle}>
          {purpose === "reconnect" ? "Before you reconnect" : "Before you connect"}
        </Title>
        <StatusBadge kind="origin" value={info.data_origin} />
      </div>

      <div className={classes.panel}>
        <div className={classes.explainBlock}>
          <Title order={3} size="h5" className={classes.subTitle}>
            The access: {info.scope_title}
          </Title>
          <p className={classes.plain}>{info.summary}</p>
          <p className={classes.muted}>
            Requested permission: <code className={classes.code}>{info.scope}</code>
          </p>
        </div>

        <Explanation info={info} />

        <div className={classes.explainBlock}>
          <Title order={3} size="h5" className={classes.subTitle}>
            The period that is searched
          </Title>
          <WindowFields
            value={{ after: period.after || info.window_after, before: period.before }}
            onChange={changeWindow}
            errors={fieldErrors}
            disabled={connecting}
          />
          <p
            className={classes.windowText}
            id={windowTextId}
            role="status"
            data-testid="gmail-window-text"
          >
            {selectedInfo
              ? selectedInfo.window_text
              : selected.error
                ? "Choose a valid period to continue."
                : "Checking the period…"}
          </p>
          <ErrorAlert
            error={periodProblem}
            title="Couldn't check this period"
            onRetry={() => void selected.refetch()}
            retrying={selected.isFetching}
          />
        </div>
      </div>

      {canConnect ? (
        <>
          <Checkbox
            checked={acknowledged}
            onChange={(event) => setAcknowledged(event.currentTarget.checked)}
            disabled={selectedInfo === null || connecting}
            aria-describedby={windowTextId}
            label={
              mode === "fixture"
                ? "I have read this and want to connect the sample mailbox for this period."
                : "I have read this. Job-Copilot may read, and never change, my application mail from this period."
            }
          />
          <div className={classes.actions}>
            <Button
              onClick={connect}
              disabled={!ready}
              loading={connecting}
              aria-describedby={ready ? undefined : hintId}
            >
              {actionLabel(mode, purpose)}
            </Button>
            {!ready ? (
              <p className={classes.muted} id={hintId}>
                Tick the box above to continue.
              </p>
            ) : mode === "google" ? (
              <p className={classes.muted}>
                You will leave this page for Google&apos;s sign-in and come back here afterwards.
              </p>
            ) : null}
          </div>
          {badAddress ? (
            <Notice tone="red" role="alert" title="The sign-in could not be opened">
              <p>
                The server answered with an address that is not Google&apos;s sign-in page, so it
                was not opened. Nothing was connected. Please tell the administrator.
              </p>
            </Notice>
          ) : null}
          <ErrorAlert
            error={connectError && !fieldErrors.after && !fieldErrors.before ? connectError : null}
            title="Couldn't connect"
            onRetry={connect}
          />
        </>
      ) : (
        <SetupNeeded
          missing={status.missing_settings ?? []}
          message={setupError ? connectError?.message : null}
          onRecheck={() => {
            connectFixture.reset();
            startOAuth.reset();
            onRecheck();
          }}
          rechecking={rechecking}
        />
      )}
    </section>
  );
}
