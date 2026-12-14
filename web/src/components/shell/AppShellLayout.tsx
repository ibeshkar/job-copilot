// What: the frame around every signed-in page: sidebar, header, main area.
// Why: one responsive, keyboard-friendly shell.
//      - From 960 px: a fixed sidebar (264 px, 220 px below 1200 px) beside a 60 px header.
//        Below 960 px: a burger opens the same sidebar in a drawer (focus is trapped inside,
//        Escape closes it, focus returns to the burger). The sidebar is `display: none` on
//        narrow screens, so hidden links cannot get focus.
//      - Header: the breadcrumb on nested pages only, then search (⌘K / Ctrl+K opens the same
//        palette), the offline badge, the notification bell, the colour scheme switch and the
//        account menu.
//      - Landmarks: <header>, <nav aria-label="Main">, <main id="main-content">.
//      - The first focusable element is "Skip to main content".
//      - Above every page: the AI key banner, only while the AI service can't be used.
// Used by: src/app/(app)/layout.tsx.

"use client";

import { AppShell, Burger, Drawer } from "@mantine/core";
import { useDisclosure, useMediaQuery } from "@mantine/hooks";
import { useEffect, type ReactNode } from "react";

import { NotificationBell } from "@/features/notifications/NotificationBell";
import { GlobalSearch, SearchButton } from "@/features/search/GlobalSearch";

import { AiKeyBanner } from "./AiKeyBanner";
import { BreadcrumbProvider, HeaderBreadcrumbs } from "./breadcrumbs";
import { ColorSchemeToggle } from "./ColorSchemeToggle";
import { OfflineBadge } from "./OfflineBadge";
import classes from "./shell.module.css";
import { Brand, Sidebar } from "./Sidebar";
import { UserMenu } from "./UserMenu";

export const MAIN_CONTENT_ID = "main-content";
const MOBILE_NAV_ID = "mobile-navigation";

/** At and above this width the sidebar is shown; below it, the drawer (960 px). */
export const SIDEBAR_QUERY = "(min-width: 60em)";

export function SkipLink() {
  return (
    <a href={`#${MAIN_CONTENT_ID}`} className={classes.skipLink}>
      Skip to main content
    </a>
  );
}

export function AppShellLayout({ children }: { children: ReactNode }) {
  const [drawerOpened, drawer] = useDisclosure(false);
  const wide = useMediaQuery(SIDEBAR_QUERY);

  // Growing the window past the breakpoint swaps the drawer for the sidebar.
  useEffect(() => {
    if (wide) drawer.close();
  }, [wide, drawer]);

  return (
    <BreadcrumbProvider>
      <SkipLink />
      <AppShell
        layout="alt"
        header={{ height: 60 }}
        navbar={{ width: { base: 220, lg: 264 }, breakpoint: "md", collapsed: { mobile: true } }}
        padding={0}
        withBorder={false}
      >
        <AppShell.Navbar className={classes.navbar} component="div" visibleFrom="md">
          <Sidebar />
        </AppShell.Navbar>

        <AppShell.Header className={classes.headerBar}>
          <div className={classes.header}>
            <div className={classes.headerStart}>
              <Burger
                hiddenFrom="md"
                opened={drawerOpened}
                onClick={drawer.toggle}
                size="sm"
                aria-label={drawerOpened ? "Close navigation" : "Open navigation"}
                aria-expanded={drawerOpened}
                aria-controls={MOBILE_NAV_ID}
              />
              <div className={classes.headerBrand}>
                <Brand />
              </div>
              <HeaderBreadcrumbs />
            </div>
            <div className={classes.headerEnd}>
              <SearchButton />
              <OfflineBadge />
              <NotificationBell />
              <ColorSchemeToggle />
              <UserMenu />
            </div>
          </div>
        </AppShell.Header>

        <Drawer
          opened={drawerOpened}
          onClose={drawer.close}
          title="Navigation"
          size={280}
          id={MOBILE_NAV_ID}
          classNames={{ body: classes.drawerBody, header: classes.drawerHeader }}
          closeButtonProps={{ "aria-label": "Close navigation" }}
          trapFocus
          returnFocus
        >
          <Sidebar onNavigate={drawer.close} />
        </Drawer>

        <AppShell.Main id={MAIN_CONTENT_ID} tabIndex={-1} className={classes.main}>
          <div className={classes.content}>
            <AiKeyBanner />
            {children}
          </div>
        </AppShell.Main>
      </AppShell>
      <GlobalSearch />
    </BreadcrumbProvider>
  );
}
