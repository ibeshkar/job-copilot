// What: the text on filled primary controls (buttons) is readable in both colour schemes.
// Why: Mantine chose that text from the light scheme only, which once put white on a light
//      dark-scheme fill (2.15:1). These tests compute what is actually rendered.
// Used by: vitest.

import {
  DEFAULT_THEME,
  getPrimaryContrastColor,
  getPrimaryShade,
  mergeMantineTheme,
} from "@mantine/core";
import { describe, expect, it } from "vitest";

import { theme, variantColorResolver } from "./theme";
import { contrast } from "./tokens";

const merged = mergeMantineTheme(DEFAULT_THEME, theme);

/** The colour a `var(--mantine-color-black|white)` reference stands for. */
function resolve(cssVar: string): string {
  if (cssVar === "var(--mantine-color-black)") return merged.black;
  if (cssVar === "var(--mantine-color-white)") return merged.white;
  throw new Error(`unexpected colour ${cssVar}`);
}

describe.each(["light", "dark"] as const)("filled primary controls, %s scheme", (scheme) => {
  it("have text that meets AA contrast on their background", () => {
    const background = merged.colors[merged.primaryColor]?.[getPrimaryShade(merged, scheme)] ?? "";
    const text = resolve(getPrimaryContrastColor(merged, scheme));
    expect(contrast(text, background)).toBeGreaterThanOrEqual(4.5);
  });
});

describe("variantColorResolver", () => {
  // Mantine passes the primary colour's name when a control has no `color` of its own.
  it("gives filled primary controls the per-scheme contrast colour", () => {
    const colors = variantColorResolver({ color: "brand", theme: merged, variant: "filled" });
    expect(colors.color).toBe("var(--mantine-primary-color-contrast)");
  });

  it("leaves other variants and colours to Mantine", () => {
    expect(variantColorResolver({ color: "red", theme: merged, variant: "filled" }).color).not.toBe(
      "var(--mantine-primary-color-contrast)",
    );
    expect(
      variantColorResolver({ color: "brand", theme: merged, variant: "light" }).color,
    ).not.toBe("var(--mantine-primary-color-contrast)");
  });
});
