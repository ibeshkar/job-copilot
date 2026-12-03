// What: the view of a connected mailbox before anything was imported: choose the period and
//       (optionally) one Gmail label, preview the historical matches, then choose to import.
// Why: nothing is written about the mailbox until the user saw the preview and pressed
//      Import. The stored preview is shown when the page is opened again; it is not run
//      again by itself.
// Used by: GmailView.tsx.

"use client";

import { Button, Checkbox, NativeSelect, Skeleton, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorAlert, RunProgress } from "@/components";
import { useStartRun, type UseTrackedRunResult } from "@/hooks";
import { api, unwrap } from "@/lib/api";

import { windowText } from "./format";
import classes from "./gmail.module.css";
import { Notice } from "./Notice";
import { PreviewResults } from "./PreviewResults";
import { gmailKeys, useGmailLabels, useSetWindow, useStoredPreview } from "./queries";
import type { GmailPreview, GmailStatus, GmailSyncResult, SyncWindow } from "./types";
import { useFollowedRun } from "./useFollowedRun";
import { WindowFields } from "./WindowFields";

export const PREVIEW_RUN_SUBJECT = "gmail:preview";
/** The most messages one preview looks at (the API's default); it says when there are more. */
export const PREVIEW_MESSAGE_LIMIT = 200;

export interface ImportSetupProps {
  status: GmailStatus;
  /** The import/sync run of the mailbox (owned by GmailView, so it survives the view change). */
  activity: UseTrackedRunResult<GmailSyncResult>;
  /** Starts the import with the user's choice about creating cards. */
  onImport: (options: { createCards: boolean }) => void;
  importStarting: boolean;
  importError: unknown;
}

const ALL_MAIL = "";

/** True when the preview was made for the period and label the mailbox is set to now. */
export function previewMatchesSelection(
  preview: Pick<GmailPreview, "window_after" | "window_before" | "label_name">,
  status: Pick<GmailStatus, "window_after" | "window_before" | "label_name">,
): boolean {
  return (
    preview.window_after === (status.window_after ?? "") &&
    (preview.window_before ?? null) === (status.window_before ?? null) &&
    (preview.label_name ?? null) === (status.label_name ?? null)
  );
}

export function ImportSetup({
  status,
  activity,
  onImport,
  importStarting,
  importError,
}: ImportSetupProps) {
  const queryClient = useQueryClient();
  const saved: SyncWindow = {
    after: status.window_after ?? "",
    before: status.window_before ?? "",
  };
  const savedLabel = status.label_id ?? ALL_MAIL;

  const [period, setPeriod] = useState<SyncWindow>(saved);
  const [labelId, setLabelId] = useState<string>(savedLabel);
  const [createCards, setCreateCards] = useState<boolean>(status.create_cards);

  const labels = useGmailLabels(true);
  const stored = useStoredPreview(true);
  const setWindow = useSetWindow();

  const previewRun = useFollowedRun<GmailPreview>(PREVIEW_RUN_SUBJECT, {
    initialRun: stored.data?.run,
    onSettled: () => void queryClient.invalidateQueries({ queryKey: gmailKeys.preview }),
  });
  const previewStarter = useStartRun<void, GmailPreview>({
    start: async (_variables, context) =>
      unwrap(
        await api.POST("/api/v1/gmail/preview", {
          params: { header: context.headers },
          body: { limit: PREVIEW_MESSAGE_LIMIT },
        }),
      ),
    onStarted: previewRun.track,
  });

  const dirty =
    period.after !== saved.after || period.before !== saved.before || labelId !== savedLabel;
  const working = setWindow.isPending || previewStarter.isStarting || previewRun.isActive;
  const importing = importStarting || activity.isActive;

  const startPreview = (): void => {
    if (working || importing) return;
    previewStarter.reset();
    if (!dirty) {
      previewStarter.start();
      return;
    }
    setWindow.mutate(
      { ...period, labelId: labelId === ALL_MAIL ? null : labelId },
      { onSuccess: () => previewStarter.start() },
    );
  };

  // The preview to show: the stored one, or the result of the run that just finished.
  const finished = previewRun.run?.status === "succeeded" ? (previewRun.run.result ?? null) : null;
  const preview = previewRun.isActive ? null : (stored.data?.preview ?? finished);
  // The import uses the saved selection. It must be the one the preview was made for.
  const stale = preview !== null && (dirty || !previewMatchesSelection(preview, status));

  const windowError = setWindow.error;
  const fieldErrors = {
    after: windowError?.fields.window_after,
    before: windowError?.fields.window_before,
  };
  const labelError = windowError?.fields.label_id;
  const otherWindowError =
    windowError && !fieldErrors.after && !fieldErrors.before && !labelError ? windowError : null;

  const labelOptions = [
    { value: ALL_MAIL, label: "All mail in the period" },
    ...(labels.data ?? []).map((label) => ({ value: label.id, label: label.name })),
  ];

  return (
    <section className={classes.section} aria-labelledby="gmail-import-title">
      <Title order={2} size="h3" id="gmail-import-title" className={classes.sectionTitle}>
        Find your past applications
      </Title>
      <p className={classes.lead}>
        Nothing has been imported yet. Choose what to search, look at the preview, then decide
        whether to import. The preview writes nothing.
      </p>

      <div className={classes.panel}>
        <Title order={3} size="h4" className={classes.subTitle}>
          1. Choose what to search
        </Title>
        <WindowFields
          value={period}
          onChange={(next) => {
            setPeriod(next);
            setWindow.reset();
          }}
          errors={fieldErrors}
          disabled={working || importing}
        />
        <div className={classes.fields}>
          <NativeSelect
            label="Gmail label (optional)"
            description="Only mail with this label is searched."
            data={labelOptions}
            value={labelId}
            onChange={(event) => {
              setLabelId(event.currentTarget.value);
              setWindow.reset();
            }}
            error={labelError}
            disabled={working || importing || labels.isPending}
          />
        </div>
        <ErrorAlert
          error={labels.error}
          title="Couldn't load the mailbox's labels"
          onRetry={() => void labels.refetch()}
          retrying={labels.isFetching}
        />
        <div className={classes.actions}>
          <Button
            variant={preview ? "default" : "filled"}
            onClick={startPreview}
            loading={setWindow.isPending || previewStarter.isStarting}
            disabled={previewRun.isActive || importing}
          >
            {preview ? "Preview again" : "Preview matches"}
          </Button>
          {stale ? (
            <p className={classes.muted} role="status">
              The selection changed after this preview was made. Preview again to see it.
            </p>
          ) : null}
        </div>
        <ErrorAlert error={otherWindowError} title="Couldn't save this selection" />
        <ErrorAlert
          error={previewStarter.error}
          title="Couldn't start the preview"
          onRetry={startPreview}
          retrying={previewStarter.isStarting}
        />
        <RunProgress
          run={previewRun.run}
          title="Previewing your mailbox"
          headingLevel={4}
          pollError={previewRun.pollError}
          onRetry={startPreview}
          retrying={previewStarter.isStarting}
          hideWhenSucceeded
        />
      </div>

      <div className={classes.panel}>
        <Title order={3} size="h4" className={classes.subTitle}>
          2. What an import would do
        </Title>
        {stored.isPending ? (
          <div role="status" aria-label="Loading the stored preview">
            <Skeleton height={64} />
          </div>
        ) : stored.error && !preview ? (
          <ErrorAlert
            error={stored.error}
            title="Couldn't load the stored preview"
            onRetry={() => void stored.refetch()}
            retrying={stored.isFetching}
          />
        ) : preview ? (
          <PreviewResults preview={preview} createCards={createCards} />
        ) : (
          <p className={classes.plain}>
            {previewRun.isActive
              ? "The preview is running…"
              : "No preview yet. Press “Preview matches” to see which emails would be imported."}
          </p>
        )}
      </div>

      {preview ? (
        <div className={classes.panel}>
          <Title order={3} size="h4" className={classes.subTitle}>
            3. Import
          </Title>
          <p className={classes.plain}>
            Importing applies the preview above to your board for:{" "}
            <strong>{windowText(status.window_after, status.window_before)}</strong>
            {status.label_name ? " (one label)" : ""}. From then on new mail is checked every{" "}
            {status.sync_interval_minutes} minutes and whenever you press “Sync now”.
          </p>
          <Checkbox
            checked={createCards}
            onChange={(event) => setCreateCards(event.currentTarget.checked)}
            disabled={importing}
            label="Create cards for past applications"
            description="One card per past application that names the employer and the role. Without it, those messages wait in the review queue and you decide one by one."
          />
          {stale ? (
            <Notice tone="amber" role="status">
              <p>
                The selection above changed after this preview was made. Preview again before
                importing.
              </p>
            </Notice>
          ) : null}
          <div className={classes.actions}>
            <Button
              onClick={() => onImport({ createCards })}
              loading={importStarting}
              disabled={stale || working || activity.isActive}
            >
              Import and start syncing
            </Button>
          </div>
          <ErrorAlert error={importError} title="Couldn't start the import" />
          <RunProgress
            run={activity.run}
            title="Importing your applications"
            headingLevel={4}
            pollError={activity.pollError}
            onRetry={() => onImport({ createCards })}
            retrying={importStarting}
            hideWhenSucceeded
          />
        </div>
      ) : null}
    </section>
  );
}
