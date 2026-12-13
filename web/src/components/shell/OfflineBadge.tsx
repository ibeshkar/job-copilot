// What: the "Offline demo data" marker in the header.
// Why: when the server runs with JOBCOPILOT_OFFLINE=true, every AI answer, search result and
//      mailbox is a built-in fixture. The user must be able to tell at a glance.

"use client";

import { Badge, VisuallyHidden } from "@mantine/core";
import { IconFlask } from "@tabler/icons-react";

import { useAuthStatus } from "@/hooks/useSession";

import { Icon } from "../Icon";
import badgeClasses from "../StatusBadge.module.css";

export const OFFLINE_BADGE_LABEL = "Offline demo data";

export function OfflineBadge() {
  const status = useAuthStatus();
  if (!status.data?.offline_mode) return null;
  return (
    <Badge
      className={badgeClasses.badge}
      data-kind="origin"
      data-value="fixture"
      data-tone="amber"
      data-testid="offline-badge"
      leftSection={<Icon icon={IconFlask} size={16} />}
      title="This server runs in offline mode: AI answers, search results and mail are built-in sample data."
    >
      <span aria-hidden="true">
        <span className="mantine-visible-from-sm">Offline demo data</span>
        <span className="mantine-hidden-from-sm">Demo data</span>
      </span>
      <VisuallyHidden>{OFFLINE_BADGE_LABEL}</VisuallyHidden>
    </Badge>
  );
}
