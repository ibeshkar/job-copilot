// What: a small, safe wrapper around sessionStorage/localStorage that React can subscribe to.
// Why: storage is missing on the server, can be blocked (private mode) or full; none of that
//      may break a page. `useStoredValue` re-renders when a key changes — in this tab (through
//      the wrapper) or in another tab (the browser's `storage` event).
// Used by: src/hooks/useTrackedRun.ts, src/hooks/useDraftAutosave.ts.

import { useCallback, useSyncExternalStore } from "react";

export type StorageArea = "session" | "local";

const listeners = new Set<() => void>();

function area(kind: StorageArea): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return kind === "session" ? window.sessionStorage : window.localStorage;
  } catch {
    return null; // access denied (blocked storage)
  }
}

function notify(): void {
  for (const listener of listeners) listener();
}

export function readStored(kind: StorageArea, key: string): string | null {
  try {
    return area(kind)?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

/** Writes a value. Returns false when storage is unavailable or full. */
export function writeStored(kind: StorageArea, key: string, value: string): boolean {
  try {
    const store = area(kind);
    if (!store) return false;
    store.setItem(key, value);
    notify();
    return true;
  } catch {
    return false;
  }
}

export function removeStored(kind: StorageArea, key: string): void {
  try {
    area(kind)?.removeItem(key);
    notify();
  } catch {
    // nothing to clean up
  }
}

/** Removes every key that starts with `prefix`. Returns how many were removed. */
export function removeStoredByPrefix(kind: StorageArea, prefix: string): number {
  const store = area(kind);
  if (!store) return 0;
  try {
    const doomed: string[] = [];
    for (let index = 0; index < store.length; index += 1) {
      const key = store.key(index);
      if (key !== null && key.startsWith(prefix)) doomed.push(key);
    }
    for (const key of doomed) store.removeItem(key);
    if (doomed.length) notify();
    return doomed.length;
  } catch {
    return 0;
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The current string under `key` (or null), kept up to date. Null on the server. */
export function useStoredValue(kind: StorageArea, key: string | null): string | null {
  const getSnapshot = useCallback(() => (key === null ? null : readStored(kind, key)), [kind, key]);
  return useSyncExternalStore(subscribe, getSnapshot, () => null);
}
