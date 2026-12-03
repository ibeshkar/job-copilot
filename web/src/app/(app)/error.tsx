// Shown when a signed-in page throws while rendering. The shell stays; the page can be retried.

"use client";

import { Button, Stack } from "@mantine/core";
import { useEffect } from "react";

import { EmptyState } from "@/components/EmptyState";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Page error", error.digest ?? error.name);
  }, [error]);

  return (
    <Stack role="alert">
      <EmptyState
        title="This page ran into a problem"
        description="Nothing was lost. Try again; if it keeps happening, reload the page."
        action={<Button onClick={reset}>Try again</Button>}
      />
    </Stack>
  );
}
