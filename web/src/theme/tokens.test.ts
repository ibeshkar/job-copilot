import { describe, expect, it } from "vitest";

import { contrast, surfaces, toneNames, tones, type SchemeName } from "./tokens";

const schemes: SchemeName[] = ["light", "dark"];
const AA_TEXT = 4.5;
const AA_UI = 3;

describe("contrast()", () => {
  it("matches the WCAG reference values", () => {
    expect(contrast("#000000", "#FFFFFF")).toBeCloseTo(21, 5);
    expect(contrast("#777777", "#FFFFFF")).toBeCloseTo(4.48, 2);
  });
});

describe.each(schemes)("%s scheme", (scheme) => {
  const s = surfaces[scheme];

  it.each([
    ["text on surface", s.text, s.surface],
    ["text on page", s.text, s.page],
    ["text on sunken", s.text, s.sunken],
    ["muted text on surface", s.textMuted, s.surface],
    ["muted text on page", s.textMuted, s.page],
    ["muted text on sunken", s.textMuted, s.sunken],
    ["accent (links) on surface", s.accent, s.surface],
    ["accent (links) on page", s.accent, s.page],
    ["text on accent (primary button)", s.onAccent, s.accent],
    ["danger text on surface", s.danger, s.surface],
    ["danger text on page", s.danger, s.page],
  ])("%s meets AA for text", (_name, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(AA_TEXT);
  });

  it.each([
    ["control border on surface", s.borderStrong, s.surface],
    ["control border on page", s.borderStrong, s.page],
    ["focus ring on surface", s.focus, s.surface],
    ["focus ring on page", s.focus, s.page],
  ])("%s meets 3:1 for UI parts", (_name, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(AA_UI);
  });

  it.each(toneNames)("badge tone %s meets AA for text", (tone) => {
    const pair = tones[scheme][tone];
    expect(contrast(pair.fg, pair.bg)).toBeGreaterThanOrEqual(AA_TEXT);
  });
});
