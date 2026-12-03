// What: the Mantine theme — type scale, spacing, colours, component defaults.
// Why: one place decides how the app looks, so pages only compose components. The reasoning
//      behind each choice is in web/DESIGN.md.
// Used by: src/app/providers.tsx (and the test renderer in src/test/render.tsx).

import {
  Anchor,
  Badge,
  Button,
  Card,
  createTheme,
  defaultVariantColorsResolver,
  Modal,
  Paper,
  rem,
  type CSSVariablesResolver,
  type VariantColorsResolver,
} from "@mantine/core";

import { brick, charcoal, pine, stone, surfaces, toneNames, tones } from "./tokens";

const SANS =
  "var(--font-sans), var(--font-sans-ext), system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
const SERIF =
  "var(--font-serif), var(--font-serif-ext), 'Iowan Old Style', 'Palatino Linotype', Georgia, serif";
const MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace";

/**
 * Mantine picks the text colour of a filled primary control from the light scheme's shade
 * only, which gave white text on the light dark-scheme teal (2.15:1). Its per-scheme primary
 * contrast variable is correct in both schemes, so filled primary controls use that.
 */
export const variantColorResolver: VariantColorsResolver = (input) => {
  const colors = defaultVariantColorsResolver(input);
  const isPrimary = !input.color || input.color === input.theme.primaryColor;
  if (input.variant === "filled" && isPrimary) {
    return { ...colors, color: "var(--mantine-primary-color-contrast)" };
  }
  return colors;
};

export const theme = createTheme({
  fontFamily: SANS,
  fontFamilyMonospace: MONO,
  headings: {
    fontFamily: SERIF,
    fontWeight: "600",
    textWrap: "balance",
    sizes: {
      h1: { fontSize: rem(28), lineHeight: "1.2" },
      h2: { fontSize: rem(21), lineHeight: "1.3" },
      h3: { fontSize: rem(17), lineHeight: "1.35" },
      h4: { fontSize: rem(15), lineHeight: "1.4" },
    },
  },
  // Body text is 16px for reading; controls and dense UI use `sm` (14px).
  fontSizes: { xs: rem(12.5), sm: rem(14), md: rem(16), lg: rem(18), xl: rem(21) },
  lineHeights: { xs: "1.4", sm: "1.45", md: "1.55", lg: "1.6", xl: "1.65" },
  // A 4px grid.
  spacing: { xs: rem(8), sm: rem(12), md: rem(16), lg: rem(24), xl: rem(32) },
  radius: { xs: rem(2), sm: rem(4), md: rem(6), lg: rem(10), xl: rem(16) },
  defaultRadius: "sm",
  colors: { pine, gray: stone, dark: charcoal, red: brick },
  primaryColor: "pine",
  primaryShade: { light: 8, dark: 3 },
  autoContrast: true,
  luminanceThreshold: 0.4,
  variantColorResolver,
  black: surfaces.light.text,
  white: "#FFFFFF",
  cursorType: "pointer",
  focusRing: "auto",
  respectReducedMotion: true,
  components: {
    // Compact density: every control defaults to `sm`.
    Button: Button.extend({ defaultProps: { size: "sm" } }),
    Badge: Badge.extend({ defaultProps: { radius: "sm", variant: "light" } }),
    Anchor: Anchor.extend({ defaultProps: { underline: "always" } }),
    Paper: Paper.extend({ defaultProps: { radius: "md" } }),
    Card: Card.extend({ defaultProps: { radius: "md", withBorder: true, padding: "md" } }),
    Modal: Modal.extend({
      defaultProps: { centered: true, radius: "md", overlayProps: { backgroundOpacity: 0.45 } },
    }),
  },
});

/** Publishes the tokens as CSS variables (`--jc-…`) and re-points a few Mantine ones. */
export const cssVariablesResolver: CSSVariablesResolver = () => {
  const forScheme = (scheme: "light" | "dark"): Record<string, string> => {
    const s = surfaces[scheme];
    const vars: Record<string, string> = {
      "--jc-color-page": s.page,
      "--jc-color-surface": s.surface,
      "--jc-color-sunken": s.sunken,
      "--jc-color-border": s.border,
      "--jc-color-border-strong": s.borderStrong,
      "--jc-color-text": s.text,
      "--jc-color-text-muted": s.textMuted,
      "--jc-color-accent": s.accent,
      "--jc-color-on-accent": s.onAccent,
      "--jc-color-focus": s.focus,
      "--jc-color-danger": s.danger,
      "--mantine-color-body": s.surface,
      "--mantine-color-text": s.text,
      "--mantine-color-dimmed": s.textMuted,
      "--mantine-color-anchor": s.accent,
      "--mantine-color-error": s.danger,
      "--mantine-color-default-border": s.border,
      "--mantine-color-placeholder": s.textMuted,
    };
    for (const tone of toneNames) {
      vars[`--jc-tone-${tone}-bg`] = tones[scheme][tone].bg;
      vars[`--jc-tone-${tone}-fg`] = tones[scheme][tone].fg;
    }
    return vars;
  };
  return {
    variables: {
      "--jc-prose-width": "70ch",
      "--jc-shell-header-height": rem(52),
      "--jc-shell-nav-width": rem(240),
    },
    light: forScheme("light"),
    dark: forScheme("dark"),
  };
};
