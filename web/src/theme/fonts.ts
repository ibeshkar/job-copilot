// What: the self-hosted typeface (Inter, variable weight and optical size), loaded with
//       next/font/local.
// Why: the app must work on a host without internet access — no font CDN. The files live in
//      ./fonts (SIL Open Font License, see LICENSE-inter.txt; taken from the
//      @fontsource-variable/inter 5.3.2 package). The family is split into a Latin and a
//      Latin-Extended file; `unicode-range` makes the browser fetch the second one only when a
//      name such as "Łukasz" needs it. One family serves headings and body text.
// Note: next/font reads these calls at build time, so every argument must be a literal —
//      the unicode ranges are written out instead of shared through a constant.

import localFont from "next/font/local";

export const sans = localFont({
  src: "./fonts/inter-latin-opsz-normal.woff2",
  weight: "100 900",
  style: "normal",
  display: "swap",
  variable: "--font-sans",
  adjustFontFallback: "Arial",
  declarations: [
    {
      prop: "unicode-range",
      value:
        "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD",
    },
  ],
});

export const sansExt = localFont({
  src: "./fonts/inter-latin-ext-opsz-normal.woff2",
  weight: "100 900",
  style: "normal",
  display: "swap",
  variable: "--font-sans-ext",
  preload: false,
  adjustFontFallback: "Arial",
  declarations: [
    {
      prop: "unicode-range",
      value:
        "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF",
    },
  ],
});

/** Class names that define the `--font-*` variables; put them on <html>. */
export const fontVariables = [sans.variable, sansExt.variable].join(" ");
