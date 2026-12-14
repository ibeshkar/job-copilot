// The frame of the public pages (sign in, sign up): the logo as in the sidebar, the offline
// marker, one centred card.

import { IconSendFilled } from "@tabler/icons-react";
import type { ReactNode } from "react";

import classes from "@/components/auth/auth.module.css";
import { Icon } from "@/components/Icon";
import { OfflineBadge } from "@/components/shell/OfflineBadge";
import shell from "@/components/shell/shell.module.css";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className={classes.page} id="main-content">
      <div className={classes.brandRow}>
        <span className={shell.brand}>
          <span className={shell.brandMark} aria-hidden="true">
            <Icon icon={IconSendFilled} size={22} />
          </span>
          <span className={shell.brandName}>Job-Copilot</span>
        </span>
        <OfflineBadge />
      </div>
      {children}
    </main>
  );
}
