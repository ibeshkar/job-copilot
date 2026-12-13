// What: the sidebar: the logo, the main navigation in groups, Help and Settings at the bottom,
//       and who is signed in. The same content fills the drawer on narrow screens.
// Why: the order follows the job search (find → apply → prepare), then the mail and chat that
//      feed it, then what the app knows about you. The current page is marked with
//      aria-current="page" as well as colour. The Inbox shows how many messages wait for your
//      decision (the Gmail review queue), as text that screen readers announce too.
// Used by: AppShellLayout.

"use client";

import { VisuallyHidden } from "@mantine/core";
import {
  IconBrain,
  IconBriefcase,
  IconCalendar,
  IconFileText,
  IconHelpCircle,
  IconHome,
  IconMail,
  IconMessageChatbot,
  IconSearch,
  IconSendFilled,
  IconSettings,
  type TablerIcon,
} from "@tabler/icons-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { useReviewQueue } from "@/features/gmail/queries";
import { useUser } from "@/hooks/useSession";
import {
  HOME_PATH,
  NAV_ITEMS,
  activeNavKey,
  type NavGroup,
  type NavItem,
  type NavKey,
} from "@/lib/routes";

import { Icon } from "../Icon";

import { initials } from "./initials";
import classes from "./shell.module.css";

const NAV_ICONS: Record<NavKey, TablerIcon> = {
  overview: IconHome,
  jobs: IconSearch,
  applications: IconBriefcase,
  cv: IconFileText,
  interview: IconCalendar,
  inbox: IconMail,
  chat: IconMessageChatbot,
  memory: IconBrain,
  help: IconHelpCircle,
  settings: IconSettings,
};

const MAIN_GROUPS: readonly NavGroup[] = ["work", "inbox", "memory"];

export const BRAND_LABEL = "Job-Copilot, go to Applications";

/** The logo: a white paper plane in a blue rounded square, and the wordmark. */
export function Brand({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <Link href={HOME_PATH} className={classes.brand} aria-label={BRAND_LABEL} onClick={onNavigate}>
      <span className={classes.brandMark} aria-hidden="true">
        <Icon icon={IconSendFilled} size={22} />
      </span>
      <span className={classes.brandName}>Job-Copilot</span>
    </Link>
  );
}

function InboxCount() {
  const review = useReviewQueue(true);
  const count = review.data?.open_count ?? 0;
  if (count === 0) return null;
  return (
    <span className={classes.navCount} data-testid="inbox-count">
      <span aria-hidden="true">{count}</span>
      <VisuallyHidden>, {count === 1 ? "1 message" : `${count} messages`} to review</VisuallyHidden>
    </span>
  );
}

function NavLink({
  item,
  active,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  onNavigate?: () => void;
}) {
  return (
    <li>
      <Link
        href={item.href}
        className={classes.navLink}
        aria-current={active ? "page" : undefined}
        onClick={onNavigate}
        data-nav={item.key}
      >
        <Icon icon={NAV_ICONS[item.key]} size={22} className={classes.navIcon} />
        <span className={classes.navLabel}>{item.label}</span>
        {item.key === "inbox" ? <InboxCount /> : null}
      </Link>
    </li>
  );
}

/** The navigation links in their groups; `<nav aria-label="Main">`. */
export function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const search = useSearchParams();
  const current = activeNavKey(pathname, search ? `?${search.toString()}` : "");
  const group = (name: NavGroup) => (
    <ul className={classes.navGroup} data-group={name} key={name}>
      {NAV_ITEMS.filter((item) => item.group === name).map((item) => (
        <NavLink key={item.key} item={item} active={item.key === current} onNavigate={onNavigate} />
      ))}
    </ul>
  );
  return (
    <nav aria-label="Main" className={classes.nav}>
      <div className={classes.navMain}>{MAIN_GROUPS.map(group)}</div>
      {group("footer")}
    </nav>
  );
}

/** Who is signed in: initials and name. The menu with Sign out is the avatar in the header. */
export function AccountRow() {
  const user = useUser();
  const name = user.display_name || user.email;
  return (
    <div className={classes.account} title={user.email}>
      <span className={classes.avatar} aria-hidden="true">
        {initials(name)}
      </span>
      <span className={classes.accountName}>
        <VisuallyHidden>Signed in as </VisuallyHidden>
        {name}
      </span>
    </div>
  );
}

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className={classes.sidebar}>
      <div className={classes.sidebarBrand}>
        <Brand onNavigate={onNavigate} />
      </div>
      <NavList onNavigate={onNavigate} />
      <AccountRow />
    </div>
  );
}
