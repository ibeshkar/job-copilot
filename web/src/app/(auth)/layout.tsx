// The frame of the public pages (sign in, sign up): brand, offline marker, one centred card.

import type { ReactNode } from "react";

import classes from "@/components/auth/auth.module.css";
import { OfflineBadge } from "@/components/shell/OfflineBadge";
import shell from "@/components/shell/shell.module.css";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className={classes.page} id="main-content">
      <div className={classes.brandRow}>
        <span className={shell.brand}>
          Job<span className={shell.brandMark}>·</span>Copilot
        </span>
        <OfflineBadge />
      </div>
      {children}
    </main>
  );
}
