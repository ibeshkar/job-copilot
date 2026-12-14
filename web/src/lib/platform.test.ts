import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { isApplePlatform, useModKeyLabel } from "./platform";

const MAC_UA =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const WINDOWS_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

describe("isApplePlatform", () => {
  it("prefers the user-agent client hint", () => {
    expect(isApplePlatform({ userAgentData: { platform: "macOS" }, platform: "Win32" })).toBe(true);
    expect(isApplePlatform({ userAgentData: { platform: "Windows" }, userAgent: MAC_UA })).toBe(
      false,
    );
  });

  it("falls back to navigator.platform, then the user-agent string", () => {
    expect(isApplePlatform({ platform: "MacIntel" })).toBe(true);
    expect(isApplePlatform({ platform: "iPhone" })).toBe(true);
    expect(isApplePlatform({ platform: "Linux x86_64" })).toBe(false);
    expect(isApplePlatform({ userAgent: MAC_UA })).toBe(true);
    expect(isApplePlatform({ userAgent: WINDOWS_UA })).toBe(false);
    expect(isApplePlatform(undefined)).toBe(false);
  });
});

describe("useModKeyLabel", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows ⌘ on a Mac and Ctrl elsewhere", () => {
    vi.stubGlobal("navigator", { platform: "MacIntel", userAgent: MAC_UA });
    expect(renderHook(() => useModKeyLabel("K")).result.current).toBe("⌘K");
    vi.stubGlobal("navigator", { platform: "Win32", userAgent: WINDOWS_UA });
    expect(renderHook(() => useModKeyLabel("K")).result.current).toBe("Ctrl K");
  });
});
