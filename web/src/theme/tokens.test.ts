import { describe, expect, it } from "vitest";

import {
  brand,
  contrast,
  indicatorNames,
  indicators,
  stageTokenNames,
  stages,
  surfaces,
  toneNames,
  tones,
  type SchemeName,
} from "./tokens";

const schemes: SchemeName[] = ["light", "dark"];
const AA_TEXT = 4.5;
const AA_UI = 3;

describe("contrast()", () => {
  it("matches the WCAG reference values", () => {
    expect(contrast("#000000", "#FFFFFF")).toBeCloseTo(21, 5);
    expect(contrast("#777777", "#FFFFFF")).toBeCloseTo(4.48, 2);
  });
});

describe("palette", () => {
  it("keeps the mockup's primary blue as the brand's middle shade", () => {
    expect(brand[6]).toBe("#0032FA");
    expect(surfaces.light.primary).toBe("#0032FA");
  });

  it("names the same tokens in both schemes", () => {
    expect(Object.keys(surfaces.dark).sort()).toEqual(Object.keys(surfaces.light).sort());
    expect(Object.keys(stages.dark).sort()).toEqual(Object.keys(stages.light).sort());
    expect(Object.keys(tones.dark).sort()).toEqual(Object.keys(tones.light).sort());
    expect(Object.keys(indicators.dark).sort()).toEqual(Object.keys(indicators.light).sort());
  });
});

describe.each(schemes)("%s scheme", (scheme) => {
  const s = surfaces[scheme];

  // Every surface that plain text can sit on.
  const textSurfaces: [string, string][] = [
    ["surface", s.surface],
    ["page", s.page],
    ["lane", s.lane],
    ["sunken", s.sunken],
    ["selected", s.selected],
    ["active", s.active],
    ["info", s.info],
  ];

  const textColours: [string, string][] = [
    ["heading", s.heading],
    ["text", s.text],
    ["secondary text", s.textSecondary],
    ["muted text", s.textMuted],
    ["accent", s.accent],
    ["link", s.link],
  ];

  const textPairs: [string, string, string][] = textColours.flatMap(([fgName, fg]) =>
    textSurfaces.map(
      ([bgName, bg]) => [`${fgName} on ${bgName}`, fg, bg] as [string, string, string],
    ),
  );

  it.each([
    ...textPairs,
    ["text on primary (primary button)", s.onPrimary, s.primary],
    ["text on primary hover", s.onPrimary, s.primaryHover],
    ["text on primary pressed", s.onPrimary, s.primaryPressed],
    ["danger text on surface", s.danger, s.surface],
    ["danger text on page", s.danger, s.page],
    ["danger text on its callout", s.danger, s.dangerBg],
    ["text on danger callout", s.text, s.dangerBg],
    ["text on extracted", s.text, s.extracted],
    ["muted text on extracted", s.textMuted, s.extracted],
    ["text on suggestion", s.text, s.suggestion],
    ["muted text on suggestion", s.textMuted, s.suggestion],
    ["text on highlight", s.text, s.highlight],
    // CV Studio issue cards: the "Extracted" and "Suggested fix" labels.
    ["amber tone label on extracted", tones[scheme].amber.fg, s.extracted],
    ["green tone label on suggestion", tones[scheme].green.fg, s.suggestion],
    // Find jobs' quick skills check: ✓ and ⚠ marks in tone colours on the info panel.
    ["green tone text on info (skill found)", tones[scheme].green.fg, s.info],
    ["amber tone text on info (skill not found)", tones[scheme].amber.fg, s.info],
  ])("%s meets AA for text", (_name, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(AA_TEXT);
  });

  it.each([
    ["control border on surface", s.borderStrong, s.surface],
    ["control border on page", s.borderStrong, s.page],
    ["control border on lane", s.borderStrong, s.lane],
    ["focus ring on surface", s.focus, s.surface],
    ["focus ring on page", s.focus, s.page],
    ["focus ring on lane", s.focus, s.lane],
    ["focus ring on selected", s.focus, s.selected],
    ["focus ring on active", s.focus, s.active],
    ["primary fill on surface", s.primary, s.surface],
    ["primary fill on page", s.primary, s.page],
    ["Gmail mark on surface", s.gmailMark, s.surface],
    // The drawn PDF page is white in both schemes.
    ["page mark outline on a white page", s.pageMarkStroke, "#FFFFFF"],
    ["Gmail mark on info", s.gmailMark, s.info],
    ["accent border (selected card) on surface", s.accent, s.surface],
    // The Inbox's open row: a blue leading edge on the selected fill, beside the list's lane.
    ["accent leading edge (selected row) on selected", s.accent, s.selected],
    ["accent leading edge (selected row) on lane", s.accent, s.lane],
    ["accent outline (drop target) on lane", s.accent, s.lane],
  ])("%s meets 3:1 for UI parts", (_name, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(AA_UI);
  });

  it("a company logo's tile stands out from cards in dark mode, matches them in light", () => {
    // Dark mode: a light tile (3:1 at least) so dark and transparent logos stay visible.
    if (scheme === "dark") expect(contrast(s.logoTile, s.surface)).toBeGreaterThanOrEqual(AA_UI);
    else expect(s.logoTile).toBe(s.surface);
  });

  it.each(toneNames)("badge tone %s meets AA for text", (tone) => {
    const pair = tones[scheme][tone];
    expect(contrast(pair.fg, pair.bg)).toBeGreaterThanOrEqual(AA_TEXT);
  });

  it.each(indicatorNames)("indicator dot %s meets 3:1 on surface and lane", (name) => {
    expect(contrast(indicators[scheme][name], s.surface)).toBeGreaterThanOrEqual(AA_UI);
    expect(contrast(indicators[scheme][name], s.lane)).toBeGreaterThanOrEqual(AA_UI);
  });

  it.each(stageTokenNames)("stage chip %s meets AA for text", (stage) => {
    const pair = stages[scheme][stage];
    expect(contrast(pair.fg, pair.bg)).toBeGreaterThanOrEqual(AA_TEXT);
  });
});
