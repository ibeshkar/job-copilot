import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DRAFT_AUTOSAVE_DELAY_MS,
  clearDraftsForUser,
  draftKey,
  useDraftAutosave,
} from "./useDraftAutosave";

const KEY = draftKey({ userId: 7, resource: "job:3:cover-letter", revision: 2 });

function stored(key = KEY): { savedAt: string; value: unknown } | null {
  const raw = window.localStorage.getItem(key);
  return raw === null ? null : (JSON.parse(raw) as { savedAt: string; value: unknown });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-01T09:00:00Z"));
});
afterEach(() => {
  vi.useRealTimers();
});

describe("draftKey", () => {
  it("names the user, the resource and the revision", () => {
    expect(KEY).toBe("jc:draft:v1:u7:job:3:cover-letter:r2");
    expect(draftKey({ userId: 8, resource: "job:3:cover-letter", revision: 2 })).not.toBe(KEY);
    expect(draftKey({ userId: 7, resource: "job:3:cover-letter", revision: 3 })).not.toBe(KEY);
  });
});

describe("useDraftAutosave", () => {
  it("writes an edit after a pause, not on every keystroke", () => {
    const { rerender, result } = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: "Dear team" },
    });
    expect(stored()).toBeNull();
    expect(result.current.hasDraft).toBe(false);

    rerender({ value: "Dear team," });
    rerender({ value: "Dear team, I" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS - 1));
    expect(stored()).toBeNull();

    act(() => vi.advanceTimersByTime(1));
    expect(stored()?.value).toBe("Dear team, I");
    expect(result.current.hasDraft).toBe(true);
    expect(result.current.savedAt?.toISOString()).toBe("2026-03-01T09:00:00.600Z");
  });

  it("hands a stored draft to onRestore on mount (edits survive a refresh)", () => {
    const first = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: "Saved text" },
    });
    first.rerender({ value: "Saved text plus my edit" });
    first.unmount(); // closing the page writes the pending edit at once
    expect(stored()?.value).toBe("Saved text plus my edit");

    const onRestore = vi.fn();
    const second = renderHook(() => useDraftAutosave(KEY, "Saved text", { onRestore }));
    expect(onRestore).toHaveBeenCalledTimes(1);
    expect(onRestore.mock.calls[0]?.[0]).toBe("Saved text plus my edit");
    expect(onRestore.mock.calls[0]?.[1]).toBeInstanceOf(Date);
    expect(second.result.current.hasDraft).toBe(true);
  });

  it("does not offer a draft that equals what is already on screen", () => {
    window.localStorage.setItem(
      KEY,
      JSON.stringify({ savedAt: "2026-03-01T08:00:00Z", value: "Same" }),
    );
    const onRestore = vi.fn();
    renderHook(() => useDraftAutosave(KEY, "Same", { onRestore }));
    expect(onRestore).not.toHaveBeenCalled();
  });

  it("clear() after a save removes the draft and makes the saved text the new baseline", () => {
    const { rerender, result } = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: "v1" },
    });
    rerender({ value: "v2" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS));
    expect(stored()?.value).toBe("v2");

    act(() => result.current.clear());
    expect(stored()).toBeNull();
    expect(result.current.hasDraft).toBe(false);

    // Nothing is written again until the text changes again.
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS * 3));
    expect(stored()).toBeNull();
    rerender({ value: "v3" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS));
    expect(stored()?.value).toBe("v3");
  });

  it("removes the draft when the user undoes the edit", () => {
    const { rerender } = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: "original" },
    });
    rerender({ value: "changed" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS));
    expect(stored()).not.toBeNull();
    rerender({ value: "original" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS));
    expect(stored()).toBeNull();
  });

  it("writes at once when the page is hidden", () => {
    const { rerender } = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: "a" },
    });
    rerender({ value: "ab" });
    act(() => {
      window.dispatchEvent(new Event("pagehide"));
    });
    expect(stored()?.value).toBe("ab");
  });

  it("keeps drafts of different revisions and users apart", () => {
    const newer = draftKey({ userId: 7, resource: "job:3:cover-letter", revision: 3 });
    window.localStorage.setItem(
      KEY,
      JSON.stringify({ savedAt: "2026-03-01T08:00:00Z", value: "old edit" }),
    );
    const onRestore = vi.fn();
    renderHook(() => useDraftAutosave(newer, "server text r3", { onRestore }));
    expect(onRestore).not.toHaveBeenCalled();
    expect(stored()?.value).toBe("old edit");
  });

  it("works with structured values", () => {
    const { rerender } = renderHook(({ value }) => useDraftAutosave(KEY, value), {
      initialProps: { value: { subject: "Hi", bullets: ["a"] } },
    });
    rerender({ value: { subject: "Hi", bullets: ["a", "b"] } });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS));
    expect(stored()?.value).toEqual({ subject: "Hi", bullets: ["a", "b"] });
  });

  it("does nothing without a key or when disabled", () => {
    const { rerender } = renderHook(
      ({ value }) => {
        useDraftAutosave(null, value);
        useDraftAutosave(KEY, value, { enabled: false });
      },
      { initialProps: { value: "a" } },
    );
    rerender({ value: "b" });
    act(() => vi.advanceTimersByTime(DRAFT_AUTOSAVE_DELAY_MS * 2));
    expect(window.localStorage.length).toBe(0);
  });

  it("ignores a corrupt stored draft", () => {
    window.localStorage.setItem(KEY, "{not json");
    const onRestore = vi.fn();
    const { result } = renderHook(() => useDraftAutosave(KEY, "text", { onRestore }));
    expect(onRestore).not.toHaveBeenCalled();
    expect(result.current.hasDraft).toBe(false);
  });
});

describe("clearDraftsForUser", () => {
  it("removes only that user's drafts", () => {
    const mine = draftKey({ userId: 7, resource: "a", revision: 1 });
    const mine2 = draftKey({ userId: 7, resource: "b", revision: 1 });
    const theirs = draftKey({ userId: 71, resource: "a", revision: 1 });
    for (const key of [mine, mine2, theirs]) window.localStorage.setItem(key, "{}");
    window.localStorage.setItem("unrelated", "1");

    expect(clearDraftsForUser(7)).toBe(2);
    expect(window.localStorage.getItem(mine)).toBeNull();
    expect(window.localStorage.getItem(theirs)).not.toBeNull();
    expect(window.localStorage.getItem("unrelated")).toBe("1");
  });
});
