// What: the breadcrumb in the header, e.g. "Applications / Senior Android Engineer".
// Why: only nested pages have one (plan, deviation 5): a top-level page's title already says
//      where you are. The page knows its trail (it has the job's title), the header draws it, so
//      the page hands its trail up through this context. <PageHeader breadcrumbs={…}> does that.
// Used by: AppShellLayout (provider and header), PageHeader (BreadcrumbTrail).

"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import classes from "./shell.module.css";

export interface Crumb {
  label: string;
  /** Leave out on the last item: it is the current page. */
  href?: string;
}

type Setter = (trail: readonly Crumb[] | null) => void;

const SetTrail = createContext<Setter | null>(null);
const Trail = createContext<readonly Crumb[] | null>(null);

export function BreadcrumbProvider({ children }: { children: ReactNode }) {
  const [trail, setTrail] = useState<readonly Crumb[] | null>(null);
  return (
    <SetTrail.Provider value={setTrail}>
      <Trail.Provider value={trail}>{children}</Trail.Provider>
    </SetTrail.Provider>
  );
}

/** Puts `trail` in the header while the calling page is shown. Outside the shell: no-op. */
export function BreadcrumbTrail({ trail }: { trail: readonly Crumb[] }) {
  const setTrail = useContext(SetTrail);
  const key = JSON.stringify(trail);
  useEffect(() => {
    if (!setTrail) return undefined;
    setTrail(JSON.parse(key) as Crumb[]);
    return () => setTrail(null);
  }, [setTrail, key]);
  return null;
}

/** The trail of the current page, or nothing on a top-level page. */
export function HeaderBreadcrumbs() {
  const trail = useContext(Trail);
  if (!trail || trail.length < 2) return null;
  return (
    <nav aria-label="Breadcrumb" className={classes.breadcrumbs} data-testid="breadcrumbs">
      <ol className={classes.crumbList}>
        {trail.map((crumb, index) => {
          const last = index === trail.length - 1;
          return (
            <li key={`${index}-${crumb.label}`} className={classes.crumb}>
              {last || !crumb.href ? (
                <span className={classes.crumbCurrent} aria-current={last ? "page" : undefined}>
                  {crumb.label}
                </span>
              ) : (
                <>
                  <Link href={crumb.href} className={classes.crumbLink}>
                    {crumb.label}
                  </Link>
                  <span className={classes.crumbSeparator} aria-hidden="true">
                    /
                  </span>
                </>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
