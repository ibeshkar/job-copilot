// What: keeps unsaved edits in localStorage so they survive a refresh, a crash or an expired
//       session.
// Why: generated drafts are edited for minutes at a time; losing that work to a reload is the
//      worst thing the editor can do. The key names the user, the resource and the revision
//      the edit started from, so a draft never leaks to another account and never overwrites
//      a newer saved revision.
// How:  - on mount (and when the key changes) a stored draft is handed to `onRestore`;
//       - every change is written after a short pause, and at once when the page is hidden
//         or closed;
//       - when the value is back to what it was on mount, the stored draft is removed;
//       - call `clear()` after a successful save.
// Used by: editors (cover letter, CV bullets, notes, claim wording, interview answers).

"use client";

import { useCallback, useEffect, useMemo, useRef } from "react";

import {
  readStored,
  removeStored,
  removeStoredByPrefix,
  useStoredValue,
  writeStored,
} from "@/lib/browser-storage";

export const DRAFT_PREFIX = "jc:draft:v1:";
export const DRAFT_AUTOSAVE_DELAY_MS = 600;

export interface DraftKeyParts {
  /** The signed-in user's id (`useUser().id`). */
  userId: number | string;
  /** What is being edited, e.g. "job:3:cover-letter". */
  resource: string;
  /** The saved revision the edit starts from (a version number or updated-at stamp). */
  revision: number | string;
}

/** The localStorage key for one user's unsaved edit of one revision of one resource. */
export function draftKey({ userId, resource, revision }: DraftKeyParts): string {
  return `${DRAFT_PREFIX}u${userId}:${resource}:r${revision}`;
}

/** Removes every stored draft of one user (called on sign-out). */
export function clearDraftsForUser(userId: number | string): number {
  return removeStoredByPrefix("local", `${DRAFT_PREFIX}u${userId}:`);
}

interface StoredDraft<T> {
  savedAt: string;
  value: T;
}

function parseDraft<T>(raw: string | null): StoredDraft<T> | null {
  if (raw === null) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null) return null;
    const { savedAt, value } = parsed as Partial<StoredDraft<T>>;
    if (typeof savedAt !== "string" || value === undefined) return null;
    return { savedAt, value };
  } catch {
    return null;
  }
}

export interface UseDraftAutosaveOptions<T> {
  /**
   * Called once after mount (and after a key change) when a stored draft differs from the
   * current value. Put it into your form state here.
   */
  onRestore?: (value: T, savedAt: Date) => void;
  /** Pause after the last change before writing. Default 600 ms. */
  delayMs?: number;
  /** Set false to stop reading and writing (default true). */
  enabled?: boolean;
}

export interface DraftAutosave {
  /** True while unsaved edits are stored for this key. */
  hasDraft: boolean;
  /** When the stored draft was last written, or null. */
  savedAt: Date | null;
  /** Remove the stored draft. Call after a successful save, or for "Discard my edits". */
  clear: () => void;
  /** Write a pending change now. */
  flush: () => void;
}

export function useDraftAutosave<T>(
  key: string | null,
  value: T,
  options: UseDraftAutosaveOptions<T> = {},
): DraftAutosave {
  const { onRestore, delayMs = DRAFT_AUTOSAVE_DELAY_MS, enabled = true } = options;
  const activeKey = enabled ? key : null;
  const serialized = useMemo(() => JSON.stringify(value), [value]);

  // Everything the timers and event handlers need, without re-subscribing on every keystroke.
  // `key: undefined` means "not started yet", so the first effect run counts as a key change.
  const state = useRef({
    key: undefined as string | null | undefined,
    serialized,
    baseline: serialized,
    pending: false,
    timer: null as ReturnType<typeof setTimeout> | null,
  });
  const onRestoreRef = useRef(onRestore);
  useEffect(() => {
    onRestoreRef.current = onRestore;
  }, [onRestore]);

  const flush = useCallback(() => {
    const current = state.current;
    if (current.timer !== null) {
      clearTimeout(current.timer);
      current.timer = null;
    }
    if (!current.pending || current.key === null || current.key === undefined) return;
    current.pending = false;
    if (current.serialized === current.baseline) {
      removeStored("local", current.key);
      return;
    }
    const existing = parseDraft<T>(readStored("local", current.key));
    if (existing !== null && JSON.stringify(existing.value) === current.serialized) return;
    const draft = `{"savedAt":${JSON.stringify(new Date().toISOString())},"value":${current.serialized}}`;
    writeStored("local", current.key, draft);
  }, []);

  useEffect(() => {
    const current = state.current;
    if (current.key !== activeKey) {
      // First run, or the key changed (other resource, new revision, other user): finish the
      // old key, then take the value on screen as the new starting point and offer a stored
      // draft for it.
      flush();
      current.key = activeKey;
      current.serialized = serialized;
      current.baseline = serialized;
      current.pending = false;
      if (activeKey === null) return;
      const stored = parseDraft<T>(readStored("local", activeKey));
      if (stored !== null && JSON.stringify(stored.value) !== serialized) {
        onRestoreRef.current?.(stored.value, new Date(stored.savedAt));
      }
      return;
    }
    if (current.serialized === serialized) return;
    // The value changed: write after a pause.
    current.serialized = serialized;
    if (activeKey === null) return;
    current.pending = true;
    if (current.timer !== null) clearTimeout(current.timer);
    current.timer = setTimeout(flush, delayMs);
  }, [activeKey, serialized, delayMs, flush]);

  // A pending change is written when the editor unmounts.
  useEffect(() => flush, [flush]);

  // Leaving the page: write at once.
  useEffect(() => {
    const onHide = (): void => {
      if (document.visibilityState === "hidden") flush();
    };
    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.removeEventListener("pagehide", flush);
      document.removeEventListener("visibilitychange", onHide);
    };
  }, [flush]);

  const clear = useCallback(() => {
    const current = state.current;
    if (current.timer !== null) clearTimeout(current.timer);
    current.timer = null;
    current.pending = false;
    current.baseline = current.serialized; // what is on screen is now the saved state
    if (typeof current.key === "string") removeStored("local", current.key);
  }, []);

  const stored = parseDraft<T>(useStoredValue("local", activeKey));
  const savedAtIso = stored?.savedAt ?? null;
  const savedAt = useMemo(() => (savedAtIso === null ? null : new Date(savedAtIso)), [savedAtIso]);

  return { hasDraft: stored !== null, savedAt, clear, flush };
}
