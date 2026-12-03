// What: the board's "Add job" dialog.
// Why: adding a job is the board's primary action; the form itself is shared with /welcome.
// Used by: BoardView.tsx.

"use client";

import { Button, Modal } from "@mantine/core";

import { AddJobForm } from "./AddJobForm";
import type { JobDetail } from "./api";

export interface AddJobModalProps {
  opened: boolean;
  onClose: () => void;
  onCreated: (job: JobDetail) => void;
}

export function AddJobModal({ opened, onClose, onCreated }: AddJobModalProps) {
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title="Add a job"
      size="lg"
      trapFocus
      returnFocus
      closeButtonProps={{ "aria-label": "Close dialog" }}
    >
      <AddJobForm
        draftResource="board:add-job"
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
