// What: the layout of every signed-in page: the session check, then the app shell.
// For page engineers: put pages in src/app/(app)/<route>/page.tsx. They render inside
// <main>; start each with <PageHeader>. `useUser()` is available in any client component.

import type { ReactNode } from "react";

import { AuthGuard } from "@/components/auth/AuthGuard";
import { AppShellLayout } from "@/components/shell/AppShellLayout";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGuard>
      <AppShellLayout>{children}</AppShellLayout>
    </AuthGuard>
  );
}
