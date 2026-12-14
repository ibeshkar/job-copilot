// What: shared submit logic of the sign-in and sign-up forms.
// Why: both do the same after the API accepted the credentials: forget anything cached for a
//      previous account, remember the new user, and go to the page that was asked for. They
//      also offer the browser's timezone, which daily saved searches run in; the server keeps
//      it only when the account has none yet.

"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { offerBrowserTimezone } from "@/features/discovery/api";
import { queryKeys, toApiError } from "@/lib/api";
import type { ApiError, UserOut } from "@/lib/api";

export function useAuthSubmit<TValues>(
  submit: (values: TValues) => Promise<UserOut>,
  options: { next: string; onFieldErrors: (fields: Readonly<Record<string, string>>) => void },
) {
  const queryClient = useQueryClient();
  const router = useRouter();
  return useMutation<UserOut, ApiError, TValues>({
    mutationFn: async (values) => {
      try {
        return await submit(values);
      } catch (error) {
        throw toApiError(error);
      }
    },
    onSuccess: (user) => {
      const status = queryClient.getQueryData(queryKeys.authStatus);
      queryClient.clear();
      if (status !== undefined) queryClient.setQueryData(queryKeys.authStatus, status);
      queryClient.setQueryData(queryKeys.me, user);
      void offerBrowserTimezone();
      router.replace(options.next);
    },
    onError: (error) => {
      if (error.hasFieldErrors) options.onFieldErrors(error.fields);
    },
  });
}
