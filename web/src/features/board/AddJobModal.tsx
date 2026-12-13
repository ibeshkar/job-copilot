// What: the board's "Add application" dialog, opened from the header (starts in Saved) or from
//       a column's "+ Add" (starts in that column).
// Why: adding a job is the board's primary action; the form itself is shared with /welcome.
//      A later stage asks for the date the user applied: it is never inferred.
// Used by: BoardView.tsx.

"use client";

import { Button, Modal } from "@mantine/core";

import type { BoardStage } from "@/theme";

import { AddJobForm } from "./AddJobForm";
import type { JobDetail } from "./api";

export interface AddJobModalProps {
  opened: boolean;
  /** The stage the new application starts in. */
  stage?: BoardStage;
  onClose: () => void;
  onCreated: (job: JobDetail) => void;
}

export function AddJobModal({ opened, stage = "saved", onClose, onCreated }: AddJobModalProps) {
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title="Add application"
      size="lg"
      trapFocus
      returnFocus
      closeButtonProps={{ "aria-label": "Close dialog" }}
    >
      <AddJobForm
        // A new stage starts a fresh form (the unsent text is kept as a draft).
        key={stage}
        draftResource="board:add-job"
        initialStage={stage}
        submitLabel="Add application"
        onCreated={onCreated}
        secondaryAction={
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
        }
      />
    </Modal>
  );
}
