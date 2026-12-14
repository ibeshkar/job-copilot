// What: "Delete review" with a confirmation that says exactly what is removed. Either its own
//       button, or (with `opened` / `onClose`) only the confirmation, opened from a menu.

"use client";

import { Button } from "@mantine/core";
import { IconTrash } from "@tabler/icons-react";
import { useState } from "react";

import { ConfirmDialog, Icon, UntrustedText } from "@/components";

import { useDeleteCvDocument } from "./api";
import type { CvDocument } from "./types";

export interface DeleteReviewProps {
  document: Pick<CvDocument, "id" | "filename">;
  onDeleted?: () => void;
  /** Controlled: the confirmation is open (no button is shown). */
  opened?: boolean;
  onClose?: () => void;
}

export function DeleteReview({
  document,
  onDeleted,
  opened: controlled,
  onClose,
}: DeleteReviewProps) {
  const [own, setOwn] = useState(false);
  const remove = useDeleteCvDocument();
  const isControlled = controlled !== undefined;
  const opened = isControlled ? controlled : own;
  const close = (): void => (isControlled ? onClose?.() : setOwn(false));
  return (
    <>
      {isControlled ? null : (
        <Button
          variant="subtle"
          size="compact-sm"
          leftSection={<Icon icon={IconTrash} size={16} />}
          onClick={() => {
            remove.reset();
            setOwn(true);
          }}
          aria-label={`Delete the review of ${document.filename}`}
        >
          Delete
        </Button>
      )}
      <ConfirmDialog
        opened={opened}
        onClose={() => {
          remove.reset();
          close();
        }}
        onConfirm={() =>
          remove.mutate(document.id, {
            onSuccess: () => {
              close();
              onDeleted?.();
            },
          })
        }
        title="Delete this CV review?"
        confirmLabel="Delete review"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        The uploaded file{" "}
        <strong>
          <UntrustedText as="span" text={document.filename} preserveLineBreaks={false} />
        </strong>
        , all its revisions (including the original), your decisions on edits, your answers to
        tailoring questions and the exported files are deleted. This cannot be undone.
      </ConfirmDialog>
    </>
  );
}
