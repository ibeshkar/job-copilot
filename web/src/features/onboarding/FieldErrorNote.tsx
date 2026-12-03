// What: the note above a form's buttons when the server refused some fields.
// Why: each message is already under its input; this says that nothing was saved and how many
//      fields to look at, and is announced to screen readers.

import { Alert } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";

export function FieldErrorNote({ count }: { count: number }) {
  return (
    <Alert
      color="red"
      variant="light"
      role="alert"
      title="Not saved yet"
      icon={<IconAlertTriangle size={18} aria-hidden="true" />}
    >
      {count === 1
        ? "One field needs a change. The message is under the marked field."
        : `${count} fields need a change. The messages are under the marked fields.`}
    </Alert>
  );
}
