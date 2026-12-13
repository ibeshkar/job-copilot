// What: a quiet banner above every signed-in page when the AI service can't be used: the
//       server has no key for it, the key was rejected, or the service can't be reached.
// Why: the app stays usable for browsing and editing without AI, but the user should learn
//      why an AI step will fail before starting one, not after. The text comes from the
//      server's key check, which names the setting to fix and never the key itself. In
//      offline demo mode the check always passes, so the demo never shows the banner.
// Used by: AppShellLayout.

"use client";

import { IconKey } from "@tabler/icons-react";
import Link from "next/link";

import { Icon } from "@/components/Icon";
import { useAiKeyStatus } from "@/hooks/useAiKeyStatus";
import { useAuthStatus } from "@/hooks/useSession";

import classes from "./shell.module.css";

export const AI_KEY_BANNER_TITLE = "AI features aren't available right now";
const FALLBACK_MESSAGE = "The AI service doesn't accept this server's key.";

export function AiKeyBanner() {
  const auth = useAuthStatus();
  const key = useAiKeyStatus();
  if (auth.data?.offline_mode) return null;
  if (key.data === undefined || key.data.ok) return null;
  return (
    <div className={classes.keyBanner} role="status" data-testid="ai-key-banner">
      <Icon icon={IconKey} className={classes.keyBannerIcon} />
      <div className={classes.keyBannerBody}>
        <p className={classes.keyBannerTitle}>{AI_KEY_BANNER_TITLE}</p>
        <p>
          {key.data.message.trim() || FALLBACK_MESSAGE} You can still browse and edit your saved
          jobs. <Link href="/settings">Check the AI setup in Settings</Link>
        </p>
      </div>
    </div>
  );
}
