// What: the root layout — <html>, fonts, global styles, providers.
// Why here: it reads the per-request CSP nonce (set by src/proxy.ts), which makes every page
//           render per request; that is what a nonce-based policy requires.

import "@mantine/core/styles.css";
import "@mantine/notifications/styles.css";
import "@mantine/dropzone/styles.css";
import "@mantine/dates/styles.css";
import "./globals.css";

import { ColorSchemeScript, mantineHtmlProps } from "@mantine/core";
import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import { fontVariables } from "@/theme/fonts";
import { browserThemeColor } from "@/theme/tokens";

import { Providers } from "./providers";

export const metadata: Metadata = {
  title: { default: "Job-Copilot", template: "%s · Job-Copilot" },
  description: "Find roles, tailor your CV and track every application in one place.",
  robots: { index: false, follow: false },
  referrer: "same-origin",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: browserThemeColor.light },
    { media: "(prefers-color-scheme: dark)", color: browserThemeColor.dark },
  ],
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="en" className={fontVariables} {...mantineHtmlProps}>
      <head>
        <ColorSchemeScript defaultColorScheme="auto" nonce={nonce} />
      </head>
      <body>
        <Providers nonce={nonce}>{children}</Providers>
      </body>
    </html>
  );
}
