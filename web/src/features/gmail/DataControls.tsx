// What: "Disconnect" and, separately, "Delete imported data", each behind a confirmation
//       that says exactly what stops and what is removed.
// Why: the user must be able to end the access and to remove what was kept, independently.
//      Disconnecting keeps the imported data unless the user asks to delete it too.
// Used by: GmailView.tsx.

"use client";

import { Button, Checkbox, Stack, Title } from "@mantine/core";
import { useState } from "react";

import { ConfirmDialog } from "@/components";

import classes from "./gmail.module.css";
import { useDeleteImportedData, useDisconnect } from "./queries";
import type { GmailDeleteData, GmailDisconnect, GmailStatus } from "./types";

export interface DataControlsProps {
  status: GmailStatus;
  /** Called after the mailbox was disconnected (the page returns to "not connected"). */
  onDisconnected: (result: GmailDisconnect) => void;
  onDataDeleted: (result: GmailDeleteData) => void;
}

/** One sentence about what a deletion removed. */
export function deletedSummary(result: GmailDeleteData): string {
  const plural = (count: number, one: string, many: string) =>
    `${count} ${count === 1 ? one : many}`;
  return `Deleted: ${plural(result.evidence_deleted, "stored message", "stored messages")}, ${plural(
    result.review_items_deleted,
    "review item",
    "review items",
  )} and ${plural(result.cards_deleted, "card", "cards")}.`;
}

export function DataControls({ status, onDisconnected, onDataDeleted }: DataControlsProps) {
  const [dialog, setDialog] = useState<"disconnect" | "delete" | null>(null);
  const [alsoDeleteData, setAlsoDeleteData] = useState(false);
  const [alsoDeleteCards, setAlsoDeleteCards] = useState(false);

  const disconnect = useDisconnect();
  const deleteData = useDeleteImportedData();

  const attached = status.state === "connected" || status.state === "reconnect_needed";
  const hasData = status.has_imported_data || status.evidence_count > 0;
  const isFixture = status.data_origin === "fixture";

  const open = (which: "disconnect" | "delete"): void => {
    setAlsoDeleteData(false);
    setAlsoDeleteCards(false);
    disconnect.reset();
    deleteData.reset();
    setDialog(which);
  };
  const close = (): void => setDialog(null);

  if (!attached && !hasData) return null;

  return (
    <section className={classes.section} aria-labelledby="gmail-data-title">
      <Title order={2} size="h3" id="gmail-data-title" className={classes.sectionTitle}>
        Disconnect and data
      </Title>
      <div className={classes.panel}>
        {attached ? (
          <div className={classes.dataRow}>
            <div className={classes.dataText}>
              <p className={classes.plain}>
                <strong>Disconnect</strong>
              </p>
              <p className={classes.muted}>
                Stops the scheduled sync, deletes the saved access here
                {isFixture ? "." : " and revokes it at Google."} Your cards stay.
              </p>
            </div>
            <Button variant="default" onClick={() => open("disconnect")}>
              Disconnect Gmail
            </Button>
          </div>
        ) : null}
        <div className={classes.dataRow}>
          <div className={classes.dataText}>
            <p className={classes.plain}>
              <strong>Delete imported data</strong>
            </p>
            <p className={classes.muted}>
              {hasData
                ? `Removes what was kept about your mail (${status.evidence_count} ${status.evidence_count === 1 ? "message" : "messages"}), the review queue and the sync position. Cards stay unless you choose otherwise.`
                : "Nothing is stored about your mail right now."}
            </p>
          </div>
          <Button variant="default" onClick={() => open("delete")} disabled={!hasData}>
            Delete imported data
          </Button>
        </div>
      </div>

      <ConfirmDialog
        opened={dialog === "disconnect"}
        onClose={close}
        onConfirm={() =>
          disconnect.mutate(
            { deleteImportedData: alsoDeleteData, deleteCreatedCards: alsoDeleteCards },
            {
              onSuccess: (result) => {
                setDialog(null);
                onDisconnected(result);
              },
            },
          )
        }
        title="Disconnect Gmail?"
        confirmLabel="Disconnect Gmail"
        danger
        loading={disconnect.isPending}
        error={disconnect.error}
      >
        <Stack gap="sm">
          <span>
            The scheduled sync stops and “Sync now” is no longer available. The saved access is
            deleted on this server
            {isFixture
              ? " (the sample mailbox has no Google access to revoke)."
              : " and revoked at Google, so the app can no longer read your mail."}{" "}
            Cards on your board stay where they are.
          </span>
          <Checkbox
            checked={alsoDeleteData}
            onChange={(event) => {
              setAlsoDeleteData(event.currentTarget.checked);
              if (!event.currentTarget.checked) setAlsoDeleteCards(false);
            }}
            disabled={disconnect.isPending}
            label="Also delete the imported email evidence"
            description="Subjects, sender domains, matched words and the review queue. Without this they stay until you delete them."
          />
          <Checkbox
            checked={alsoDeleteCards}
            onChange={(event) => setAlsoDeleteCards(event.currentTarget.checked)}
            disabled={!alsoDeleteData || disconnect.isPending}
            label="Also delete the cards that were created from email"
            description="Only cards the import created. Cards you added yourself always stay."
          />
        </Stack>
      </ConfirmDialog>

      <ConfirmDialog
        opened={dialog === "delete"}
        onClose={close}
        onConfirm={() =>
          deleteData.mutate(
            { deleteCreatedCards: alsoDeleteCards },
            {
              onSuccess: (result) => {
                setDialog(null);
                onDataDeleted(result);
              },
            },
          )
        }
        title="Delete imported data?"
        confirmLabel="Delete imported data"
        danger
        loading={deleteData.isPending}
        error={deleteData.error}
      >
        <Stack gap="sm">
          <span>
            Everything kept about your mail is removed: {status.evidence_count} stored{" "}
            {status.evidence_count === 1 ? "message" : "messages"}, the review queue, the stored
            preview and the sync position. This cannot be undone.
            {status.state === "connected"
              ? " The mailbox stays connected; to track it again you preview and import again."
              : ""}
          </span>
          <Checkbox
            checked={alsoDeleteCards}
            onChange={(event) => setAlsoDeleteCards(event.currentTarget.checked)}
            disabled={deleteData.isPending}
            label="Also delete the cards that were created from email"
            description="Only cards the import created. Without this every card stays on the board."
          />
        </Stack>
      </ConfirmDialog>
    </section>
  );
}
