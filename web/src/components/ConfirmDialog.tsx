// What: asks "are you sure?" before an action that cannot be undone.
// Why: built on Mantine's Modal, which traps focus inside the dialog, closes on Escape and
//      gives focus back to the button that opened it. Focus starts on Cancel, so pressing
//      Enter by reflex does not confirm.

"use client";

import { Button, Group, Modal, Stack, Text, TextInput } from "@mantine/core";
import { useState, type ReactNode } from "react";

import { ErrorAlert } from "./ErrorAlert";

export interface ConfirmDialogProps {
  opened: boolean;
  /** Called for Cancel, Escape, the close button and a click outside. */
  onClose: () => void;
  onConfirm: () => void;
  /** The question, e.g. "Delete this job?". */
  title: string;
  /** What will happen, in one or two sentences. */
  children: ReactNode;
  /** The confirm button's text; say what it does ("Delete job"), not "OK". */
  confirmLabel: string;
  cancelLabel?: string;
  /** Style the confirm button as destructive. */
  danger?: boolean;
  /** True while the action runs: disables both buttons and blocks closing. */
  loading?: boolean;
  /** An error from the action; shown inside the dialog. */
  error?: unknown;
  /** Require the user to type this word (e.g. "DELETE") before confirming. */
  requireText?: string;
}

export function ConfirmDialog({
  opened,
  onClose,
  onConfirm,
  title,
  children,
  confirmLabel,
  cancelLabel = "Cancel",
  danger = false,
  loading = false,
  error,
  requireText,
}: ConfirmDialogProps) {
  const [typed, setTyped] = useState("");
  const textMatches = requireText === undefined || typed.trim() === requireText;

  const close = (): void => {
    if (loading) return;
    setTyped("");
    onClose();
  };

  return (
    <Modal
      opened={opened}
      onClose={close}
      title={title}
      closeOnEscape={!loading}
      closeOnClickOutside={!loading}
      withCloseButton={!loading}
      closeButtonProps={{ "aria-label": "Close dialog" }}
      trapFocus
      returnFocus
      size="md"
    >
      <Stack gap="md">
        <Text component="div" size="sm">
          {children}
        </Text>
        {requireText !== undefined ? (
          <TextInput
            label={`Type ${requireText} to confirm`}
            value={typed}
            onChange={(event) => setTyped(event.currentTarget.value)}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            disabled={loading}
          />
        ) : null}
        <ErrorAlert error={error} />
        <Group justify="flex-end" gap="xs">
          <Button variant="default" onClick={close} disabled={loading} data-autofocus>
            {cancelLabel}
          </Button>
          <Button
            color={danger ? "red" : undefined}
            onClick={onConfirm}
            loading={loading}
            disabled={!textMatches}
          >
            {confirmLabel}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
