// What: the client-side providers around the whole app: Mantine (theme, colour scheme),
//       notifications, TanStack Query and the Logo.dev key; plus what happens when the API
//       says "not signed in".
// Used by: src/app/layout.tsx.

"use client";

import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import { QueryClientProvider } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { LogoKeyProvider } from "@/hooks/useCompanyLogos";
import { makeQueryClient, setUnauthorizedHandler, unauthorizedRedirectTarget } from "@/lib/api";
import { cssVariablesResolver, theme } from "@/theme";

/** 401 answers that arrive together (one per open query) cause one navigation, not many. */
const UNAUTHORIZED_DEDUPE_MS = 3000;

export interface ProvidersProps {
  children: ReactNode;
  /** The CSP nonce of this response, for the <style> tag Mantine injects. */
  nonce?: string;
  /** The web server's Logo.dev publishable key; null: initials only. */
  logoKey?: string | null;
}

export function Providers({ children, nonce, logoKey = null }: ProvidersProps) {
  const [queryClient] = useState(makeQueryClient);
  const router = useRouter();

  // A 401 from any API call: go to the sign-in page and come back here afterwards.
  // On the sign-in pages nothing happens (no loop). Several requests that fail together
  // navigate once.
  useEffect(() => {
    let last: { target: string; at: number } | null = null;
    return setUnauthorizedHandler(() => {
      const target = unauthorizedRedirectTarget(window.location);
      if (target === null) return;
      const now = Date.now();
      if (last !== null && last.target === target && now - last.at < UNAUTHORIZED_DEDUPE_MS) return;
      last = { target, at: now };
      router.replace(target);
    });
  }, [router]);

  return (
    <MantineProvider
      theme={theme}
      cssVariablesResolver={cssVariablesResolver}
      defaultColorScheme="auto"
      getStyleNonce={nonce ? () => nonce : undefined}
    >
      <Notifications position="top-right" limit={4} />
      <QueryClientProvider client={queryClient}>
        <LogoKeyProvider value={logoKey}>{children}</LogoKeyProvider>
      </QueryClientProvider>
    </MantineProvider>
  );
}
