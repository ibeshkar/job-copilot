// What: TanStack Query defaults and the shared query keys.
// Why: an answer in the 4xx range will not change by asking again, so it is never retried;
//      network failures and 5xx get two more attempts. Mutations are never retried
//      automatically (a write may have happened) — except starting a run, which is safe
//      because it carries an idempotency key (src/hooks/useStartRun.ts).

import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "./errors";

export const MAX_QUERY_RETRIES = 2;

/** Retry rule for reads: never on 4xx, never when the error says retrying cannot help. */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (failureCount >= MAX_QUERY_RETRIES) return false;
  if (error instanceof ApiError) {
    if (error.isClientError) return false;
    return error.status === 0 || error.status >= 500;
  }
  return false;
}

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: shouldRetryQuery,
        staleTime: 15_000,
        refetchOnWindowFocus: true,
        refetchOnReconnect: true,
      },
      mutations: { retry: false },
    },
  });
}

/** Query keys owned by the scaffold. Feature code adds its own (e.g. ["jobs", id]). */
export const queryKeys = {
  authStatus: ["auth", "status"] as const,
  me: ["auth", "me"] as const,
  /** GET /settings/ai-key: shared by the settings page and the shell's key banner. */
  aiKey: ["settings", "ai-key"] as const,
  /** GET /settings/display: the user's company-logo switch (logos everywhere, Settings). */
  display: ["settings", "display"] as const,
  run: (runId: string) => ["runs", runId] as const,
};
