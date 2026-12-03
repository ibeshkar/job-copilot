// What: the main navigation links, used by the desktop sidebar and the mobile drawer.

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS, isActivePath } from "@/lib/routes";

import classes from "./shell.module.css";

export interface NavListProps {
  /** Called after a link was activated (the drawer closes itself with it). */
  onNavigate?: () => void;
}

export function NavList({ onNavigate }: NavListProps) {
  const pathname = usePathname();
  return (
    <ul className={classes.navList}>
      {NAV_ITEMS.map((item) => {
        const active = isActivePath(pathname, item.href);
        return (
          <li key={item.href}>
            <Link
              href={item.href}
              className={classes.navLink}
              aria-current={active ? "page" : undefined}
              onClick={onNavigate}
            >
              {item.label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
