// What: which keyboard the user has, for shortcut hints: "⌘K" on Apple devices, "Ctrl K"
//       elsewhere. Read in the browser only, after hydration.
// Why: the server can't know the platform, so it renders no hint, and the browser fills it
//      in once (no "Ctrl K" flash on a Mac, no hydration mismatch). The newer
//      `navigator.userAgentData.platform` ("macOS") comes first; `navigator.platform`
//      ("MacIntel", "iPhone") and the user-agent string are the fallbacks. The visual
//      baselines run in a Linux container, so they show "Ctrl K".
// Used by: src/features/search/GlobalSearch.tsx.

import { useSyncExternalStore } from "react";

type NavigatorLike = {
  userAgentData?: { platform?: string };
  platform?: string;
  userAgent?: string;
};

const APPLE = /mac|iphone|ipad|ipod/i;

/** True on macOS, iOS and iPadOS. */
export function isApplePlatform(nav: NavigatorLike | undefined): boolean {
  if (!nav) return false;
  const hint = nav.userAgentData?.platform;
  if (hint) return APPLE.test(hint);
  if (nav.platform) return APPLE.test(nav.platform);
  return APPLE.test(nav.userAgent ?? "");
}

const noSubscription = () => () => {};

/** "⌘K" style for Apple keyboards, "Ctrl K" style otherwise; null while rendering on the
 *  server and during hydration. */
export function useModKeyLabel(key: string): string | null {
  return useSyncExternalStore(
    noSubscription,
    () => (isApplePlatform(navigator as NavigatorLike) ? `⌘${key}` : `Ctrl ${key}`),
    () => null,
  );
}
