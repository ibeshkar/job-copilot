// What: does the AI provider accept the server's key? GET /api/v1/settings/ai-key.
// Why: the shell shows a banner on every page when it doesn't, and the settings page shows the
//      same answer. The server asks the provider at most every 5 minutes (and never in offline
//      mode, where the answer is always "ok"), so the browser keeps the answer as long and does
//      not ask again on every navigation. The answer carries no key, only `ok` and a message.
// Used by: <AiKeyBanner> in the app shell, SettingsView.

"use client";

import { useQuery } from "@tanstack/react-query";

import { api, queryKeys, toApiError, unwrap, type ApiError, type Schemas } from "@/lib/api";

export type AiKeyStatus = Schemas["AiKeyStatus"];

/** As long as the server caches its own check (app/services/server_status.py). */
export const AI_KEY_STALE_MS = 5 * 60_000;

export function useAiKeyStatus() {
  return useQuery<AiKeyStatus, ApiError>({
    queryKey: queryKeys.aiKey,
    queryFn: async ({ signal }) => {
      try {
        return unwrap(await api.GET("/api/v1/settings/ai-key", { signal }));
      } catch (error) {
        throw toApiError(error);
      }
    },
    staleTime: AI_KEY_STALE_MS,
    refetchOnWindowFocus: false,
  });
}
