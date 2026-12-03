// What: the frame around every signed-in page: header, navigation, main area.
// Why: one responsive, keyboard-friendly shell.
//      - Desktop (>= 48em): a fixed sidebar. Narrow screens: a burger opens the same links in
//        a drawer (focus is trapped inside, Escape closes it, focus returns to the burger).
//        The sidebar is `display: none` on narrow screens, so hidden links cannot get focus.
//      - Landmarks: <header>, <nav aria-label="Main">, <main id="main-content">.
//      - The first focusable element is "Skip to main content".
//      - Above every page: the AI key banner, only while the AI service can't be used.
// Used by: src/app/(app)/layout.tsx.

"use client";

import { AppShell, Burger, Drawer } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import Link from "next/link";
import type { ReactNode } from "react";

import { HOME_PATH } from "@/lib/routes";

import { AiKeyBanner } from "./AiKeyBanner";
import { ColorSchemeToggle } from "./ColorSchemeToggle";
import { NavList } from "./NavList";
import { OfflineBadge } from "./OfflineBadge";
import classes from "./shell.module.css";
import { UserMenu } from "./UserMenu";

export const MAIN_CONTENT_ID = "main-content";
const MOBILE_NAV_ID = "mobile-navigation";

export function SkipLink() {
  return (
    <a href={`#${MAIN_CONTENT_ID}`} className={classes.skipLink}>
      Skip to main content
    </a>
  );
}

export function Brand() {
  return (
    <Link href={HOME_PATH} className={classes.brand} aria-label="Job-Copilot, go to the board">
      Job<span className={classes.brandMark}>·</span>Copilot
    </Link>
  );
}

export function AppShellLayout({ children }: { children: ReactNode }) {
  const [drawerOpened, drawer] = useDisclosure(false);

  return (
    <>
      <SkipLink />
      <AppShell
        header={{ height: 52 }}
        navbar={{ width: 240, breakpoint: "sm", collapsed: { mobile: true } }}
        padding="md"
        withBorder={false}
      >
        <AppShell.Header>
          <div className={classes.header}>
            <div className={classes.headerStart}>
              <Burger
                opened={drawerOpened}
                onClick={drawer.toggle}
                hiddenFrom="sm"
                size="sm"
                aria-label={drawerOpened ? "Close navigation" : "Open navigation"}
                aria-expanded={drawerOpened}
                aria-controls={MOBILE_NAV_ID}
              />
              <Brand />
            </div>
            <div className={classes.headerEnd}>
              <OfflineBadge />
              <ColorSchemeToggle />
              <UserMenu />
            </div>
          </div>
        </AppShell.Header>

        <AppShell.Navbar className={classes.navbar} visibleFrom="sm" aria-label="Main">
          <NavList />
        </AppShell.Navbar>

        <Drawer
          opened={drawerOpened}
          onClose={drawer.close}
          title="Navigation"
          size={280}
          hiddenFrom="sm"
          id={MOBILE_NAV_ID}
          closeButtonProps={{ "aria-label": "Close navigation" }}
          trapFocus
          returnFocus
        >
          <nav aria-label="Main">
            <NavList onNavigate={drawer.close} />
          </nav>
        </Drawer>

        <AppShell.Main id={MAIN_CONTENT_ID} tabIndex={-1} className={classes.main}>
          <div className={classes.content}>
            <AiKeyBanner />
            {children}
          </div>
        </AppShell.Main>
      </AppShell>
    </>
  );
}
