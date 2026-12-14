// What: the Mantine theme — type scale, spacing, radii, colours, component defaults.
// Why: one place decides how the app looks, so pages only compose components. Layers, in
//      order: tokens.ts (values) → this file (Mantine defaults, sizes, CSS variables) →
//      components.module.css (the Styles API classes named here) → shared components →
//      page CSS modules. The reasoning behind each choice is in docs/design/REDESIGN_PLAN.md
//      and web/DESIGN.md.
// Used by: src/app/providers.tsx (and the test renderer in src/test/render.tsx).

import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Checkbox,
  createTheme,
  defaultVariantColorsResolver,
  Drawer,
  Input,
  InputWrapper,
  Menu,
  Modal,
  MultiSelect,
  NativeSelect,
  Notification,
  NumberInput,
  Paper,
  PasswordInput,
  Popover,
  rem,
  SegmentedControl,
  Select,
  Table,
  Tabs,
  Textarea,
  TextInput,
  Title,
  Tooltip,
  type CSSVariablesResolver,
  type MantineSize,
  type VariantColorsResolver,
} from "@mantine/core";

import classes from "./components.module.css";
import {
  brand,
  navy,
  overlayColor,
  indicatorNames,
  indicators,
  red,
  shadows,
  slate,
  stageTokenNames,
  stages,
  surfaces,
  toneNames,
  tones,
  type SchemeName,
} from "./tokens";

const SANS =
  "var(--font-sans), var(--font-sans-ext), Inter, system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
const MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace";

/** Control heights: 48 px is the default, 40 px the compact size (`size="sm"`). */
export const CONTROL_HEIGHTS: Record<string, number> = { xs: 32, sm: 40, md: 48, lg: 52, xl: 56 };
const CONTROL_PADDING_X: Record<string, number> = { xs: 12, sm: 16, md: 20, lg: 24, xl: 28 };
const CONTROL_FONT_SIZE: Record<string, number> = { xs: 14, sm: 15, md: 16, lg: 16, xl: 18 };
/** Square icon buttons. `lg` (40 px) is the header's size. */
const ICON_BUTTON_SIZES: Record<string, number> = { xs: 24, sm: 32, md: 36, lg: 40, xl: 48 };

/** Status chips: 28 px (lg) is the default; md and sm for dense rows. */
const BADGE_SIZES: Record<string, { height: number; fontSize: number; paddingX: number }> = {
  xs: { height: 20, fontSize: 12, paddingX: 6 },
  sm: { height: 22, fontSize: 12, paddingX: 8 },
  md: { height: 24, fontSize: 13, paddingX: 9 },
  lg: { height: 28, fontSize: 14, paddingX: 10 },
  xl: { height: 32, fontSize: 16, paddingX: 12 },
};

function sizeOf(table: Record<string, number>, size: MantineSize | string | undefined) {
  return table[size ?? "md"];
}

/**
 * Mantine picks the text colour of a filled primary control from the light scheme's shade
 * only. Its per-scheme primary contrast variable is correct in both schemes, so filled
 * primary controls use that, on the token fills (rest, hover) of the scheme.
 */
export const variantColorResolver: VariantColorsResolver = (input) => {
  const colors = defaultVariantColorsResolver(input);
  const isPrimary = !input.color || input.color === input.theme.primaryColor;
  if (input.variant === "filled" && isPrimary) {
    return {
      ...colors,
      background: "var(--jc-color-primary)",
      hover: "var(--jc-color-primary-hover)",
      color: "var(--mantine-primary-color-contrast)",
    };
  }
  return colors;
};

export const theme = createTheme({
  fontFamily: SANS,
  fontFamilyMonospace: MONO,
  headings: {
    fontFamily: SANS,
    fontWeight: "700",
    textWrap: "balance",
    sizes: {
      // Page title, detail title, panel title, card title.
      h1: { fontSize: rem(40), lineHeight: "1.2", fontWeight: "750" },
      h2: { fontSize: rem(30), lineHeight: "1.2667", fontWeight: "700" },
      h3: { fontSize: rem(22), lineHeight: "1.3636", fontWeight: "700" },
      h4: { fontSize: rem(18), lineHeight: "1.3333", fontWeight: "650" },
      h5: { fontSize: rem(16), lineHeight: "1.5", fontWeight: "650" },
      h6: { fontSize: rem(14), lineHeight: "1.4286", fontWeight: "650" },
    },
  },
  // Body text is 16/24; metadata 14/20.
  fontSizes: { xs: rem(12), sm: rem(14), md: rem(16), lg: rem(18), xl: rem(22) },
  lineHeights: { xs: "1.3333", sm: "1.4286", md: "1.5", lg: "1.4444", xl: "1.3636" },
  // md (960 px) is where the sidebar turns into a drawer; lg (1200 px) where it narrows.
  // Keep in step with postcss.config.mjs.
  breakpoints: { xs: "36em", sm: "48em", md: "60em", lg: "75em", xl: "88em" },
  // A 4px grid.
  spacing: { xs: rem(8), sm: rem(12), md: rem(16), lg: rem(24), xl: rem(32) },
  // 10 px on cards and controls (md), 14 px on panels (lg).
  radius: { xs: rem(4), sm: rem(6), md: rem(10), lg: rem(14), xl: rem(20) },
  defaultRadius: "md",
  shadows: {
    xs: "var(--jc-shadow-card)",
    sm: "var(--jc-shadow-card)",
    md: "var(--jc-shadow-overlay)",
    lg: "var(--jc-shadow-overlay)",
    xl: "var(--jc-shadow-dialog)",
  },
  colors: { brand, gray: slate, dark: navy, red },
  primaryColor: "brand",
  primaryShade: { light: 6, dark: 5 },
  autoContrast: true,
  luminanceThreshold: 0.4,
  variantColorResolver,
  black: surfaces.light.text,
  white: surfaces.light.surface,
  cursorType: "pointer",
  focusRing: "auto",
  focusClassName: classes.focus,
  respectReducedMotion: true,
  components: {
    Title: Title.extend({ classNames: { root: classes.title } }),
    Anchor: Anchor.extend({ defaultProps: { underline: "always" } }),

    // Buttons: 48 px by default, 40 px compact (size="sm"); primary solid, secondary
    // (variant="default") outlined white.
    Button: Button.extend({
      defaultProps: { size: "md" },
      classNames: { root: classes.button },
      vars: (_theme, props) => {
        if (props.size?.startsWith("compact")) return { root: {} };
        return {
          root: {
            "--button-height": rem(sizeOf(CONTROL_HEIGHTS, props.size)),
            "--button-padding-x": rem(sizeOf(CONTROL_PADDING_X, props.size)),
            "--button-fz": rem(sizeOf(CONTROL_FONT_SIZE, props.size)),
          },
        };
      },
    }),
    ActionIcon: ActionIcon.extend({
      classNames: { root: classes.actionIcon },
      vars: (_theme, props) => {
        const size = ICON_BUTTON_SIZES[(props.size as string) ?? "md"];
        return { root: size ? { "--ai-size": rem(size) } : {} };
      },
    }),

    // Inputs: 48 px by default, 40 px compact; radius 10; a 3:1 outline.
    Input: Input.extend({
      classNames: { input: classes.input },
      vars: (_theme, props) => ({
        wrapper: { "--input-height": rem(sizeOf(CONTROL_HEIGHTS, props.size)) },
      }),
    }),
    InputWrapper: InputWrapper.extend({
      classNames: { label: classes.inputLabel, description: classes.inputDescription },
    }),
    TextInput: TextInput.extend({ defaultProps: { size: "md" } }),
    PasswordInput: PasswordInput.extend({ defaultProps: { size: "md" } }),
    Textarea: Textarea.extend({ defaultProps: { size: "md" } }),
    NativeSelect: NativeSelect.extend({ defaultProps: { size: "md" } }),
    NumberInput: NumberInput.extend({ defaultProps: { size: "md" } }),
    Select: Select.extend({ defaultProps: { size: "md", comboboxProps: { shadow: "md" } } }),
    MultiSelect: MultiSelect.extend({
      defaultProps: { size: "md", comboboxProps: { shadow: "md" } },
    }),
    Checkbox: Checkbox.extend({ defaultProps: { radius: "sm" } }),
    SegmentedControl: SegmentedControl.extend({ defaultProps: { radius: "md" } }),

    // Status chip: a quiet, rounded label; colour comes from <StatusBadge>/<StageChip>.
    Badge: Badge.extend({
      defaultProps: { radius: "sm", variant: "light", size: "lg" },
      classNames: { root: classes.badge },
      vars: (_theme, props) => {
        const size = BADGE_SIZES[(props.size as string) ?? "lg"];
        if (!size) return { root: {} };
        return {
          root: {
            "--badge-height": rem(size.height),
            "--badge-fz": rem(size.fontSize),
            "--badge-padding-x": rem(size.paddingX),
          },
        };
      },
    }),

    // Cards (radius 10) and panels (Paper, radius 14).
    Card: Card.extend({
      defaultProps: { radius: "md", withBorder: true, padding: "md", shadow: "xs" },
      classNames: { root: classes.card },
    }),
    Paper: Paper.extend({
      defaultProps: { radius: "lg" },
      classNames: { root: classes.paper },
    }),

    // Tabs: 16/22 semibold labels, a 1 px list line and a 4 px primary underline.
    Tabs: Tabs.extend({
      classNames: { list: classes.tabsList, tab: classes.tab },
      // Mantine types only --tabs-color/--tabs-radius here but applies every variable given:
      // no border on the tabs themselves (the underline is drawn by .tab::after), a 1 px line.
      vars: () => ({
        root: {
          "--tabs-list-border-width": "0px",
          "--tab-border-color": "var(--jc-color-border)",
        } as unknown as Record<"--tabs-color", string>,
      }),
    }),

    Menu: Menu.extend({
      defaultProps: { radius: "md", shadow: "md" },
      classNames: {
        dropdown: classes.menuDropdown,
        item: classes.menuItem,
        label: classes.menuLabel,
      },
    }),
    Popover: Popover.extend({ defaultProps: { radius: "md", shadow: "md" } }),
    Modal: Modal.extend({
      defaultProps: {
        centered: true,
        radius: "lg",
        shadow: "xl",
        padding: "lg",
        overlayProps: { backgroundOpacity: 0.45, color: "var(--jc-overlay-color)" },
      },
      classNames: { title: classes.dialogTitle, header: classes.dialogHeader },
    }),
    Drawer: Drawer.extend({
      defaultProps: {
        shadow: "xl",
        overlayProps: { backgroundOpacity: 0.45, color: "var(--jc-overlay-color)" },
      },
      classNames: { title: classes.dialogTitle, header: classes.dialogHeader },
    }),
    Table: Table.extend({
      defaultProps: { verticalSpacing: "sm", horizontalSpacing: "md" },
      classNames: { table: classes.table, th: classes.th, td: classes.td },
    }),
    Tooltip: Tooltip.extend({
      defaultProps: { radius: "sm", openDelay: 300, withArrow: true },
      classNames: { tooltip: classes.tooltip },
    }),
    Notification: Notification.extend({
      defaultProps: { radius: "md", withBorder: true },
      classNames: { root: classes.notification, title: classes.notificationTitle },
    }),
    Alert: Alert.extend({ defaultProps: { radius: "md" } }),
  },
});

/** Publishes the tokens as CSS variables (`--jc-…`) and re-points a few Mantine ones. */
export const cssVariablesResolver: CSSVariablesResolver = () => {
  const forScheme = (scheme: SchemeName): Record<string, string> => {
    const s = surfaces[scheme];
    const vars: Record<string, string> = {
      "--jc-color-page": s.page,
      "--jc-color-surface": s.surface,
      "--jc-color-lane": s.lane,
      "--jc-color-sunken": s.sunken,
      "--jc-color-border": s.border,
      "--jc-color-divider": s.divider,
      "--jc-color-control-border": s.controlBorder,
      "--jc-color-border-strong": s.borderStrong,
      "--jc-color-heading": s.heading,
      "--jc-color-text": s.text,
      "--jc-color-text-secondary": s.textSecondary,
      "--jc-color-text-muted": s.textMuted,
      "--jc-color-accent": s.accent,
      "--jc-color-link": s.link,
      "--jc-color-primary": s.primary,
      "--jc-color-primary-hover": s.primaryHover,
      "--jc-color-primary-pressed": s.primaryPressed,
      "--jc-color-on-primary": s.onPrimary,
      "--jc-color-active": s.active,
      "--jc-color-selected": s.selected,
      "--jc-color-info": s.info,
      "--jc-color-info-border": s.infoBorder,
      "--jc-color-focus": s.focus,
      "--jc-color-extracted": s.extracted,
      "--jc-color-suggestion": s.suggestion,
      "--jc-color-highlight": s.highlight,
      "--jc-color-page-mark": s.pageMark,
      "--jc-color-page-mark-stroke": s.pageMarkStroke,
      "--jc-color-gmail-mark": s.gmailMark,
      "--jc-color-logo-tile": s.logoTile,
      "--jc-color-danger": s.danger,
      "--jc-color-danger-bg": s.dangerBg,
      "--jc-shadow-card": shadows[scheme].card,
      "--jc-shadow-overlay": shadows[scheme].overlay,
      "--jc-shadow-dialog": shadows[scheme].dialog,
      "--jc-overlay-color": overlayColor[scheme],
      "--mantine-color-body": s.page,
      "--mantine-color-text": s.text,
      "--mantine-color-dimmed": s.textMuted,
      "--mantine-color-anchor": s.link,
      "--mantine-color-error": s.danger,
      "--mantine-color-placeholder": s.textMuted,
      // Secondary controls (variant="default"): outlined, on the card surface.
      "--mantine-color-default": s.surface,
      "--mantine-color-default-hover": s.lane,
      "--mantine-color-default-color": s.text,
      "--mantine-color-default-border": s.controlBorder,
    };
    for (const tone of toneNames) {
      vars[`--jc-tone-${tone}-bg`] = tones[scheme][tone].bg;
      vars[`--jc-tone-${tone}-fg`] = tones[scheme][tone].fg;
    }
    for (const name of indicatorNames) {
      vars[`--jc-indicator-${name}`] = indicators[scheme][name];
    }
    for (const stage of stageTokenNames) {
      vars[`--jc-stage-${stage}-dot`] = stages[scheme][stage].dot;
      vars[`--jc-stage-${stage}-bg`] = stages[scheme][stage].bg;
      vars[`--jc-stage-${stage}-fg`] = stages[scheme][stage].fg;
    }
    return vars;
  };
  return {
    variables: {
      "--jc-prose-width": "70ch",
      "--jc-shell-header-height": rem(60),
      "--jc-shell-nav-width": rem(264),
      "--jc-shell-nav-width-narrow": rem(220),
      "--jc-page-padding": rem(32),
      "--jc-radius-card": rem(10),
      "--jc-radius-panel": rem(14),
      "--jc-control-height": rem(48),
      "--jc-control-height-compact": rem(40),
      "--jc-duration": "150ms",
      "--jc-ease": "cubic-bezier(0, 0, 0.2, 1)",
    },
    light: forScheme("light"),
    dark: forScheme("dark"),
  };
};
