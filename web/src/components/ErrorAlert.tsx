// What: shows an error from the API: the safe message, any field errors, and Retry when
//       retrying can help.
// Why: one look and one behaviour for every failure. The message comes from the server's error
//      shape (already written for users); nothing technical is shown.

"use client";

import { Alert, Button, List, Stack, Text } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";

import { toApiError } from "@/lib/api";

export interface ErrorAlertProps {
  /** Anything that was thrown; it is normalised with `toApiError`. Renders nothing when null. */
  error: unknown;
  /** Heading of the alert. Default "That didn't work". */
  title?: string;
  /** Called by the Retry button. The button shows only when the error is retryable. */
  onRetry?: () => void;
  retryLabel?: string;
  /** True while the retry is running (disables the button and shows a spinner). */
  retrying?: boolean;
  /** Human names for field keys, e.g. `{ email: "Email" }`. Unknown keys show as they are. */
  fieldLabels?: Record<string, string>;
  /** Hide the field list when the form already shows each message under its input. */
  hideFields?: boolean;
}

export function ErrorAlert({
  error,
  title = "That didn't work",
  onRetry,
  retryLabel = "Try again",
  retrying = false,
  fieldLabels = {},
  hideFields = false,
}: ErrorAlertProps) {
  if (error === null || error === undefined) return null;
  const apiError = toApiError(error);
  const fields = hideFields ? [] : Object.entries(apiError.fields);

  return (
    <Alert
      color="red"
      variant="light"
      title={title}
      icon={<IconAlertTriangle size={18} aria-hidden="true" />}
      role="alert"
      data-error-code={apiError.code}
    >
      <Stack gap="xs" align="flex-start">
        <Text size="sm">{apiError.message}</Text>
        {fields.length > 0 ? (
          <List size="sm" spacing={2}>
            {fields.map(([field, message]) => (
              <List.Item key={field}>
                <strong>{fieldLabels[field] ?? field}:</strong> {message}
              </List.Item>
            ))}
          </List>
        ) : null}
        {onRetry && apiError.retryable ? (
          <Button variant="default" size="xs" onClick={onRetry} loading={retrying}>
            {retryLabel}
          </Button>
        ) : null}
      </Stack>
    </Alert>
  );
}
