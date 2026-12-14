// What: `useMatchMedia(query, serverValue)`: whether a CSS media query matches, safe to use
//       in components the server renders.
// Why: Mantine's `useMediaQuery(query, initial, { getInitialValueInEffect: false })` ignores
//      `initial` on the server and answers false there, while the browser's first render
//      answers the real value. On a wide screen the server drew the narrow layout and the
//      browser the wide one: a hydration mismatch (seen on /dev/components with SplitView),
//      after which React re-renders the whole page on the client. useSyncExternalStore
//      renders `serverValue` on the server and during hydration, then the real value; a
//      component mounted later in the browser starts with the real value (no flash).
// Used by: src/components/SplitView.tsx, src/features/board/BoardView.tsx,
//          src/features/discovery/ListingsSplit.tsx, src/features/gmail/InboxView.tsx,
//          src/features/overview/OverviewView.tsx.

import { useCallback, useSyncExternalStore } from "react";

function canMatch(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function";
}

export function useMatchMedia(query: string, serverValue: boolean): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      if (!canMatch()) return () => {};
      const list = window.matchMedia(query);
      list.addEventListener?.("change", onChange);
      return () => list.removeEventListener?.("change", onChange);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => (canMatch() ? window.matchMedia(query).matches : serverValue),
    () => serverValue,
  );
}
