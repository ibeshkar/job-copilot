// What: who is signed in. `useSessionQuery` asks GET /api/v1/auth/me; `useUser` returns the
//       user inside the signed-in part of the app; `useSignOut` ends the session.
// Why: identity lives in an HttpOnly cookie that scripts cannot read, so the only way to know
//      is to ask the API. The answer is cached by TanStack Query under queryKeys.me.
// Used by: <AuthGuard>, the user menu, the sign-in pages, draft autosave keys.

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";

import { api, queryKeys, toApiError, unwrap } from "@/lib/api";
import type { ApiError, AuthStatus, UserOut } from "@/lib/api";
import { removeStoredByPrefix } from "@/lib/browser-storage";

import { clearDraftsForUser } from "./useDraftAutosave";
import { RUN_STORAGE_PREFIX } from "./useTrackedRun";

export const UserContext = createContext<UserOut | null>(null);

/** The signed-in user. Only call it below <AuthGuard> (every page in the (app) group). */
export function useUser(): UserOut {
  const user = useContext(UserContext);
  if (user === null) {
    throw new Error("useUser() needs a signed-in user: render it inside the (app) layout.");
  }
  return user;
}

/** GET /auth/me. A 401 is an answer ("nobody is signed in"), not something to retry. */
export function useSessionQuery() {
  return useQuery<UserOut, ApiError>({
    queryKey: queryKeys.me,
    queryFn: async ({ signal }) => {
      try {
        return unwrap(await api.GET("/api/v1/auth/me", { signal }));
      } catch (error) {
        throw toApiError(error);
      }
    },
    staleTime: 60_000,
  });
}

/** GET /auth/status: is registration open, is the server in offline demo mode. */
export function useAuthStatus() {
  return useQuery<AuthStatus, ApiError>({
    queryKey: queryKeys.authStatus,
    queryFn: async ({ signal }) => {
      try {
        return unwrap(await api.GET("/api/v1/auth/status", { signal }));
      } catch (error) {
        throw toApiError(error);
      }
    },
    staleTime: 5 * 60_000,
  });
}

/**
 * Ends the session on the server, then forgets everything cached in this browser for the
 * user: query data, saved run ids and unsaved drafts.
 */
export function useSignOut(options: { onSignedOut?: () => void } = {}) {
  const queryClient = useQueryClient();
  const user = useContext(UserContext);
  return useMutation<void, ApiError, void>({
    mutationFn: async () => {
      try {
        await api.POST("/api/v1/auth/logout");
      } catch (error) {
        throw toApiError(error);
      }
    },
    onSuccess: () => {
      if (user !== null) clearDraftsForUser(user.id);
      removeStoredByPrefix("session", RUN_STORAGE_PREFIX);
      queryClient.clear();
      options.onSignedOut?.();
    },
  });
}
