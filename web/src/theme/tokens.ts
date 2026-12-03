// What: the design tokens — the only place raw colour values are written down.
// Why: every colour pair that carries text is checked against WCAG AA in tokens.test.ts, in the
//      light and the dark scheme. Components use the CSS variables generated from these
//      (`--jc-…`, see theme.ts), never hex values.

import type { MantineColorsTuple } from "@mantine/core";

export type SchemeName = "light" | "dark";

/** Text and surface colours for one colour scheme. */
export interface SurfaceTokens {
  /** Page background behind cards. */
  page: string;
  /** Cards, inputs, dialogs. */
  surface: string;
  /** Recessed areas: code, quoted evidence, the "original" side of a diff. */
  sunken: string;
  /** Dividers and card outlines (decorative, no contrast requirement). */
  border: string;
  /** Outlines of interactive controls (3:1 against surface and page). */
  borderStrong: string;
  text: string;
  textMuted: string;
  /** Links and the primary action. */
  accent: string;
  /** Text placed on `accent`. */
  onAccent: string;
  /** Keyboard focus ring (3:1 against surface and page). */
  focus: string;
  danger: string;
}

export const surfaces: Record<SchemeName, SurfaceTokens> = {
  light: {
    page: "#F5F4EF",
    surface: "#FFFFFF",
    sunken: "#ECEAE3",
    border: "#D5D1C6",
    borderStrong: "#857F72",
    text: "#1D1C19",
    textMuted: "#57534A",
    accent: "#0C5F58",
    onAccent: "#FFFFFF",
    focus: "#0C5F58",
    danger: "#A3281C",
  },
  dark: {
    page: "#171614",
    surface: "#201F1C",
    sunken: "#121110",
    border: "#3A3832",
    borderStrong: "#857F72",
    text: "#ECE9E1",
    textMuted: "#B3AEA2",
    accent: "#74BEB4",
    onAccent: "#0B2623",
    focus: "#74BEB4",
    danger: "#F4B5AC",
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
    neutral: { bg: "#ECEAE3", fg: "#45423B" },
    blue: { bg: "#E1ECF9", fg: "#1B4F8A" },
    violet: { bg: "#EFE6F8", fg: "#5B2C8C" },
    green: { bg: "#DFF1E3", fg: "#1C5E2E" },
    red: { bg: "#F9E3E0", fg: "#8E2A1E" },
    amber: { bg: "#FBEFD0", fg: "#6E4A00" },
    orange: { bg: "#F6E6D6", fg: "#703C0C" },
  },
  dark: {
    neutral: { bg: "#2E2C28", fg: "#D5D1C6" },
    blue: { bg: "#17314F", fg: "#A9CCF5" },
    violet: { bg: "#33214A", fg: "#D5B8F2" },
    green: { bg: "#173A22", fg: "#A5DDB3" },
    red: { bg: "#4A1F19", fg: "#F4B5AC" },
    amber: { bg: "#453400", fg: "#F3D27A" },
    orange: { bg: "#45301A", fg: "#EFC89D" },
  },
};

export const toneNames = Object.keys(tones.light) as ToneName[];

// Mantine wants ten shades per colour, light to dark.
export const pine: MantineColorsTuple = [
  "#E8F4F2",
  "#CFE7E3",
  "#A3D3CC",
  "#74BEB4",
  "#4DAA9E",
  "#2F9588",
  "#1B7D72",
  "#0F6A61",
  "#0C5F58",
  "#084A44",
];

/** Warm neutrals (replaces Mantine's blue-ish gray). */
export const stone: MantineColorsTuple = [
  "#F5F4EF",
  "#ECEAE3",
  "#E0DDD3",
  "#D5D1C6",
  "#B5B0A3",
  "#857F72",
  "#6B665C",
  "#57534A",
  "#33312C",
  "#1D1C19",
];

/** Dark-scheme surfaces, light (text) to dark (deepest background). */
export const charcoal: MantineColorsTuple = [
  "#ECE9E1",
  "#C9C5BA",
  "#B3AEA2",
  "#857F72",
  "#3A3832",
  "#2E2C28",
  "#262521",
  "#201F1C",
  "#171614",
  "#121110",
];

export const brick: MantineColorsTuple = [
  "#FDF1EF",
  "#F9E3E0",
  "#F4B5AC",
  "#EB8A7C",
  "#DE6453",
  "#CD4634",
  "#B93425",
  "#A3281C",
  "#8E2A1E",
  "#6E1D14",
];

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
