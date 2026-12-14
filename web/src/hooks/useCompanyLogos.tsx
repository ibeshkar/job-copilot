// What: whether company logos are shown on this page, and the key to load them with.
// Why: one answer for every <CompanyLogo>: a key configured on the web server, not offline
//      mode (GET /auth/status) and the user's own switch (GET /settings/display, saved with
//      the account so it follows them to other devices). While any of these is still
//      loading, logos are off: no request leaves the browser before the answer is known.
// Used by: src/components/CompanyLogo.tsx, the settings page, src/app/providers.tsx.

"use client";

import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";

import { api, queryKeys, toApiError, unwrap, type ApiError, type Schemas } from "@/lib/api";
import { cleanLogoKey, logosAllowed } from "@/lib/logos";

import { useAuthStatus } from "./useSession";

export type DisplaySettings = Schemas["DisplayOut"];

const LogoKeyContext = createContext<string | null>(null);

/** Puts the web server's Logo.dev key (or null) at the disposal of every logo below. */
export function LogoKeyProvider({
  value,
  children,
}: {
  value: string | null;
  children: ReactNode;
}) {
  // Checked again here: an empty or malformed value means "no key", never a broken address.
  return <LogoKeyContext.Provider value={cleanLogoKey(value)}>{children}</LogoKeyContext.Provider>;
}

/** The web server's Logo.dev publishable key, or null when none is configured. */
export function useLogoKey(): string | null {
  return useContext(LogoKeyContext);
}

export async function fetchDisplaySettings(signal?: AbortSignal): Promise<DisplaySettings> {
  try {
    return unwrap(await api.GET("/api/v1/settings/display", { signal }));
  } catch (error) {
    throw toApiError(error);
  }
}

export function useDisplaySettings(enabled = true) {
  return useQuery<DisplaySettings, ApiError>({
    queryKey: queryKeys.display,
    queryFn: ({ signal }) => fetchDisplaySettings(signal),
    staleTime: 5 * 60_000,
    enabled,
  });
}

export interface CompanyLogos {
  /** True when the browser may load logos now. */
  enabled: boolean;
  key: string | null;
}

export function useCompanyLogos(): CompanyLogos {
  const key = useLogoKey();
  const status = useAuthStatus();
  const offline = status.data?.offline_mode;
  // Without a key, or offline, the user's switch is never needed: don't even ask for it.
  const display = useDisplaySettings(key !== null && offline === false);
  const preference = display.isError ? false : display.data?.company_logos;
  const enabled = logosAllowed({ key, offline, preference });
  return { enabled, key: enabled ? key : null };
}
