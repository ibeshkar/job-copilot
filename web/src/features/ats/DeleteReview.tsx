// What: "Delete review" with a confirmation that says exactly what is removed.

"use client";

import { Button } from "@mantine/core";
import { IconTrash } from "@tabler/icons-react";
import { useState } from "react";

import { ConfirmDialog, UntrustedText } from "@/components";

import { useDeleteCvDocument } from "./api";
import type { CvDocument } from "./types";

export interface DeleteReviewProps {
  document: Pick<CvDocument, "id" | "filename">;
  onDeleted?: () => void;
}

export function DeleteReview({ document, onDeleted }: DeleteReviewProps) {
  const [opened, setOpened] = useState(false);
  const remove = useDeleteCvDocument();
  return (
    <>
      <Button
        variant="subtle"
        size="compact-sm"
        leftSection={<IconTrash size={14} aria-hidden="true" />}
        onClick={() => {
          remove.reset();
          setOpened(true);
        }}
        aria-label={`Delete the review of ${document.filename}`}
      >
        Delete
      </Button>
      <ConfirmDialog
        opened={opened}
        onClose={() => setOpened(false)}
        onConfirm={() =>
          remove.mutate(document.id, {
            onSuccess: () => {
              setOpened(false);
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
