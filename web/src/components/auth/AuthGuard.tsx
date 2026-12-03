// What: lets the signed-in part of the app render only once GET /auth/me has answered.
// Why: the proxy (src/proxy.ts) only knows whether a session cookie is present. Whether it is
//      still valid is the API's call: a 401 sends the visitor to /login?next=<this page>
//      (done by the API client's 401 handler, src/app/providers.tsx). Other failures (server
//      down) show an error with Retry instead of bouncing to the sign-in page.
// Used by: src/app/(app)/layout.tsx.

"use client";

import { Loader } from "@mantine/core";
import type { ReactNode } from "react";

import { ErrorAlert } from "@/components/ErrorAlert";
import shell from "@/components/shell/shell.module.css";
import { UserContext, useSessionQuery } from "@/hooks/useSession";

function FullPage({ children }: { children: ReactNode }) {
  return (
    <main className={shell.fullPage} id="main-content">
      {children}
    </main>
  );
}

export function AuthGuard({ children }: { children: ReactNode }) {
  const session = useSessionQuery();

  if (session.data) {
    return <UserContext.Provider value={session.data}>{children}</UserContext.Provider>;
  }
  if (session.error && !session.error.isUnauthorized) {
    return (
      <FullPage>
        <ErrorAlert
          error={session.error}
          title="Job-Copilot can't load right now"
          onRetry={() => void session.refetch()}
          retrying={session.isFetching}
        />
      </FullPage>
    );
  }
  return (
    <FullPage>
      <div role="status" aria-live="polite" className={shell.fullPage} style={{ minHeight: 0 }}>
        <Loader size="sm" aria-hidden="true" />
        <span>{session.error ? "Taking you to sign in…" : "Checking your session…"}</span>
      </div>
    </FullPage>
  );
}
