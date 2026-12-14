// What: the design tokens — the only place raw colour values are written down.
// Why: every colour pair that carries text is checked against WCAG AA in tokens.test.ts, in the
//      light and the dark scheme. Components use the CSS variables generated from these
//      (`--jc-…`, see theme.ts), never hex values.
// Source: the light values are the redesign palette (docs/design/REDESIGN_PLAN.md, taken from
//      the reference images in docs/design/reference/). The mockups are light only; the dark
//      values are a navy/slate palette derived with the same names and checked the same way.

import type { MantineColorsTuple } from "@mantine/core";

export type SchemeName = "light" | "dark";

/** Text, surface and state colours for one colour scheme. */
export interface SurfaceTokens {
  /** Canvas: the page background behind cards and panels. */
  page: string;
  /** Cards, panels, inputs, dialogs, the sidebar and the header. */
  surface: string;
  /** Board lanes and other grouped areas that sit on the canvas. */
  lane: string;
  /** Recessed areas: code, quoted evidence, the "original" side of a diff, count pills. */
  sunken: string;
  /** Card and panel outlines (decorative, no contrast requirement). */
  border: string;
  /** Hairlines inside a card or list (decorative). */
  divider: string;
  /** Outline of outlined buttons and filter chips; their text label identifies them. */
  controlBorder: string;
  /** Outline of inputs, checkboxes and switches: the outline identifies them (3:1). */
  borderStrong: string;
  /** Page and card titles. */
  heading: string;
  /** Body text. */
  text: string;
  /** Secondary text: labels, supporting lines. */
  textSecondary: string;
  /** Metadata: dates, counts, hints. */
  textMuted: string;
  /** Accent text and icons: the active nav item, the selected tab, accent headings. */
  accent: string;
  /** Inline links. */
  link: string;
  /** The primary action's fill. */
  primary: string;
  primaryHover: string;
  primaryPressed: string;
  /** Text and icons placed on `primary`. */
  onPrimary: string;
  /** Active navigation item, current-step fill. */
  active: string;
  /** A selected row or card. */
  selected: string;
  /** Information callouts ("Application updated", "How your CV matches"). */
  info: string;
  infoBorder: string;
  /** Keyboard focus ring (3:1 against every surface). */
  focus: string;
  /** CV Studio: what the parser extracted (amber). */
  extracted: string;
  /** CV Studio: a suggested fix (green). */
  suggestion: string;
  /** A highlighted region or matched phrase. */
  highlight: string;
  /** CV Studio: an issue's place on a drawn PDF page. The page is white in both schemes, so
   *  these do not change with the scheme. Fill (multiplied over the text) and outline. */
  pageMark: string;
  pageMarkStroke: string;
  /** The small Gmail mark on a card moved by Gmail tracking (3:1 on surface and info). */
  gmailMark: string;
  /** Behind a company logo image: white in light mode; a light tile in dark mode, so dark
   *  and transparent logos stay visible (instead of Logo.dev's `theme=dark` variants). */
  logoTile: string;
  /** Error text and icons. */
  danger: string;
  /** Error callout background. */
  dangerBg: string;
}

export const surfaces: Record<SchemeName, SurfaceTokens> = {
  light: {
    page: "#F3F6FA",
    surface: "#FFFFFF",
    lane: "#F6F8FB",
    sunken: "#EEF2F7",
    border: "#DCE3EE",
    divider: "#E8EDF4",
    controlBorder: "#CBD5E1",
    borderStrong: "#768498",
    heading: "#050713",
    text: "#181A23",
    textSecondary: "#475569",
    textMuted: "#596579",
    accent: "#0032FA",
    link: "#0030DD",
    primary: "#0032FA",
    primaryHover: "#002BD8",
    primaryPressed: "#0022AB",
    onPrimary: "#FFFFFF",
    active: "#DDE9FD",
    selected: "#ECF2FE",
    info: "#E9F0FD",
    infoBorder: "#B9CEFF",
    focus: "#2456ED",
    extracted: "#FEF5E4",
    suggestion: "#EAFDEC",
    highlight: "#FEF1D4",
    pageMark: "#FCE3A6",
    pageMarkStroke: "#C77700",
    gmailMark: "#C5221F",
    logoTile: "#FFFFFF",
    danger: "#991B1B",
    dangerBg: "#FEE2E2",
  },
  dark: {
    page: "#0B1120",
    surface: "#111A2E",
    lane: "#0E1628",
    sunken: "#1A2439",
    border: "#26324A",
    divider: "#1D2840",
    controlBorder: "#34425E",
    borderStrong: "#6F7E9A",
    heading: "#F5F7FC",
    text: "#E2E8F2",
    textSecondary: "#BAC5D6",
    textMuted: "#9DAAC0",
    accent: "#8DA6FF",
    link: "#9BB1FF",
    primary: "#3D5CFF",
    primaryHover: "#3352F0",
    primaryPressed: "#2944D6",
    onPrimary: "#FFFFFF",
    active: "#1C2B57",
    selected: "#16223F",
    info: "#142144",
    infoBorder: "#2E4A8F",
    focus: "#7B97FF",
    extracted: "#33270F",
    suggestion: "#11301E",
    highlight: "#3A2C0C",
    pageMark: "#FCE3A6",
    pageMarkStroke: "#C77700",
    gmailMark: "#F28B82",
    logoTile: "#F5F7FC",
    danger: "#FCA5A5",
    dangerBg: "#3B1418",
  },
};

/** A badge colour pair. `fg` on `bg` meets 4.5:1. */
export interface TonePair {
  bg: string;
  fg: string;
}

export type ToneName = "neutral" | "blue" | "violet" | "green" | "red" | "amber" | "orange";

export const tones: Record<SchemeName, Record<ToneName, TonePair>> = {
  light: {
    neutral: { bg: "#EEF2F7", fg: "#3E4A5C" },
    blue: { bg: "#E1EAFE", fg: "#0029C2" },
    violet: { bg: "#EEE8FD", fg: "#5B2BB5" },
    green: { bg: "#DDF5E3", fg: "#146C2E" },
    red: { bg: "#FEE2E2", fg: "#991B1B" },
    amber: { bg: "#FEF1D4", fg: "#7A4A00" },
    orange: { bg: "#FDE9D7", fg: "#8A3B0B" },
  },
  dark: {
    neutral: { bg: "#1E2940", fg: "#C7D0DE" },
    blue: { bg: "#172A5C", fg: "#AFC2FF" },
    violet: { bg: "#2B2152", fg: "#CDB8FF" },
    green: { bg: "#12321F", fg: "#9EE0B0" },
    red: { bg: "#3B1418", fg: "#FCA5A5" },
    amber: { bg: "#3A2C0C", fg: "#F5D27A" },
    orange: { bg: "#3D2410", fg: "#F6BE8E" },
  },
};

export const toneNames = Object.keys(tones.light) as ToneName[];

/**
 * A board stage's colours: the dot beside the column title, and the chip (`fg` on `bg`
 * meets 4.5:1). The dot is never the only signal: a text label is always next to it.
 * "closed" is the Rejected stage, shown neutral.
 */
export interface StageTokens {
  dot: string;
  bg: string;
  fg: string;
}

export type StageTokenName = "saved" | "applied" | "interview" | "offer" | "closed";

export const stages: Record<SchemeName, Record<StageTokenName, StageTokens>> = {
  light: {
    saved: { dot: "#4A586E", bg: "#EEF2F7", fg: "#334155" },
    applied: { dot: "#0B4DEB", bg: "#DCE7FD", fg: "#0029C2" },
    interview: { dot: "#E6A322", bg: "#FEF1D4", fg: "#7A3D05" },
    offer: { dot: "#13893A", bg: "#DDF5E3", fg: "#11632A" },
    closed: { dot: "#8A94A6", bg: "#EEF1F5", fg: "#4A5568" },
  },
  dark: {
    saved: { dot: "#94A3B8", bg: "#1E2940", fg: "#C7D0DE" },
    applied: { dot: "#6C8CFF", bg: "#172A5C", fg: "#AFC2FF" },
    interview: { dot: "#F0B544", bg: "#3A2C0C", fg: "#F5D27A" },
    offer: { dot: "#3FBF6A", bg: "#12321F", fg: "#9EE0B0" },
    closed: { dot: "#6F7E9A", bg: "#1A2235", fg: "#A9B4C7" },
  },
};

export const stageTokenNames = Object.keys(stages.light) as StageTokenName[];

/**
 * Small status marks: the dot beside a CV Studio issue (by severity) and the dot of the
 * "N issues" summary. 3:1 against the surfaces they sit on; text always says the same.
 */
export type IndicatorName = "red" | "amber" | "green" | "neutral";

export const indicators: Record<SchemeName, Record<IndicatorName, string>> = {
  light: { red: "#D92D20", amber: "#C77700", green: "#13893A", neutral: "#768498" },
  dark: { red: "#F87171", amber: "#F0B544", green: "#3FBF6A", neutral: "#94A3B8" },
};

export const indicatorNames = Object.keys(indicators.light) as IndicatorName[];

// Mantine wants ten shades per colour, light to dark.

/** The primary blue, built around #0032FA (shade 6). */
export const brand: MantineColorsTuple = [
  "#ECF2FE",
  "#DDE9FD",
  "#B9CEFF",
  "#8DA6FF",
  "#6283FF",
  "#3D5CFF",
  "#0032FA",
  "#002BD8",
  "#0022AB",
  "#001A80",
];

/** Cool neutrals (replaces Mantine's gray). */
export const slate: MantineColorsTuple = [
  "#F3F6FA",
  "#EEF2F7",
  "#E8EDF4",
  "#DCE3EE",
  "#CBD5E1",
  "#94A3B8",
  "#768498",
  "#596579",
  "#475569",
  "#181A23",
];

/** Dark-scheme surfaces, light (text) to dark (deepest background). */
export const navy: MantineColorsTuple = [
  "#E2E8F2",
  "#BAC5D6",
  "#9DAAC0",
  "#6F7E9A",
  "#34425E",
  "#26324A",
  "#1A2439",
  "#111A2E",
  "#0B1120",
  "#070B16",
];

export const red: MantineColorsTuple = [
  "#FEF2F2",
  "#FEE2E2",
  "#FECACA",
  "#FCA5A5",
  "#F87171",
  "#EF4444",
  "#DC2626",
  "#B91C1C",
  "#991B1B",
  "#7F1D1D",
];

/** Elevation: soft, cool shadows (light) and deeper ones that still read on navy (dark). */
export interface ShadowTokens {
  /** Cards at rest. */
  card: string;
  /** Menus, popovers, tooltips, notifications. */
  overlay: string;
  /** Modals and drawers. */
  dialog: string;
}

export const shadows: Record<SchemeName, ShadowTokens> = {
  light: {
    card: "0 1px 2px rgb(15 23 42 / 0.05)",
    overlay: "0 8px 24px rgb(15 23 42 / 0.12), 0 1px 3px rgb(15 23 42 / 0.08)",
    dialog: "0 24px 48px rgb(15 23 42 / 0.18)",
  },
  dark: {
    card: "0 1px 2px rgb(0 0 0 / 0.35)",
    overlay: "0 8px 24px rgb(0 0 0 / 0.5), 0 1px 3px rgb(0 0 0 / 0.4)",
    dialog: "0 24px 48px rgb(0 0 0 / 0.6)",
  },
};

/** Modal and drawer backdrops. */
export const overlayColor: Record<SchemeName, string> = {
  light: "#0B1120",
  dark: "#000000",
};

/** The browser's address-bar colour (the page background) per scheme. */
export const browserThemeColor: Record<SchemeName, string> = {
  light: surfaces.light.page,
  dark: surfaces.dark.page,
};

/** WCAG relative luminance of a `#RRGGBB` colour. */
export function luminance(hex: string): number {
  const value = hex.replace("#", "");
  const channel = (start: number): number => {
    const srgb = parseInt(value.slice(start, start + 2), 16) / 255;
    return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(2) + 0.0722 * channel(4);
}

/** WCAG contrast ratio between two `#RRGGBB` colours (1 to 21). */
export function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (light + 0.05) / (dark + 0.05);
}
