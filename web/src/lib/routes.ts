// What: route names, the navigation list, and the rules for "where to go after sign-in".
// Why: the server-side proxy (src/proxy.ts), the auth pages and the shell must agree on which
//      paths are public and which `next` targets are safe to redirect to.

export const SESSION_COOKIE = "jc_session";
export const LOGIN_PATH = "/login";
export const REGISTER_PATH = "/register";
export const HOME_PATH = "/overview";

const PUBLIC_PATHS = [LOGIN_PATH, REGISTER_PATH] as const;

/** True for pages that can be seen without signing in. */
export function isPublicPath(pathname: string, isDevelopment = false): boolean {
  if ((PUBLIC_PATHS as readonly string[]).includes(pathname)) return true;
  // The component gallery only exists in development (src/app/dev/components).
  return isDevelopment && (pathname === "/dev" || pathname.startsWith("/dev/"));
}

/**
 * The page to open after signing in. Accepts only a path on this site: a full URL, a
 * protocol-relative URL ("//host") or a backslash trick would send the user to another site.
 */
export function safeNextPath(next: string | null | undefined, fallback = HOME_PATH): string {
  if (!next) return fallback;
  if (!next.startsWith("/") || next.startsWith("//") || next.includes("\\")) return fallback;
  if (/[\u0000-\u001f\u007f]/.test(next)) return fallback;
  try {
    const url = new URL(next, "http://localhost");
    if (url.origin !== "http://localhost") return fallback;
    if (isPublicPath(url.pathname) || url.pathname === "/") return fallback;
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/_next/")) return fallback;
    return url.pathname + url.search + url.hash;
  } catch {
    return fallback;
  }
}

/** The sign-in URL that returns to `current` (a path with query) afterwards. */
export function loginUrl(current?: string | null): string {
  const next = safeNextPath(current, "");
  return next ? `${LOGIN_PATH}?next=${encodeURIComponent(next)}` : LOGIN_PATH;
}

export type NavKey =
  | "overview"
  | "jobs"
  | "applications"
  | "cv"
  | "interview"
  | "inbox"
  | "chat"
  | "memory"
  | "help"
  | "settings";

/** Sidebar groups, top to bottom; "footer" sits at the bottom above the account row. */
export type NavGroup = "work" | "inbox" | "memory" | "footer";

export interface NavItem {
  key: NavKey;
  href: string;
  /** The visible label; also the page's <h1> and the start of its <title>. */
  label: string;
  /** One line about the page: the empty state, the gallery. */
  description: string;
  group: NavGroup;
  /**
   * A stand-in link until the page exists (P6 builds Overview and Interview prep). It is never
   * marked as the current page unless it matches the address exactly, query included.
   */
  temporary?: boolean;
}

/** The Interview prep list (jobs in the Interview stage and their practice sessions). */
export const INTERVIEW_PREP_PATH = "/interview";

/** The main navigation, in the order of the job seeker's journey. */
export const NAV_ITEMS: readonly NavItem[] = [
  {
    key: "overview",
    href: HOME_PATH,
    label: "Overview",
    description: "What needs your attention today.",
    group: "work",
  },
  {
    key: "jobs",
    href: "/jobs",
    label: "Find jobs",
    description: "Search live job sources and save roles.",
    group: "work",
  },
  {
    key: "applications",
    href: "/board",
    label: "Applications",
    description: "Every application and where it stands.",
    group: "work",
  },
  {
    key: "cv",
    href: "/cv",
    label: "CV Studio",
    description: "Check how a CV survives automated parsing, fix it and export it.",
    group: "work",
  },
  {
    key: "interview",
    href: INTERVIEW_PREP_PATH,
    label: "Interview prep",
    description: "Practise for the applications in the Interview stage.",
    group: "work",
  },
  {
    key: "inbox",
    href: "/gmail",
    label: "Inbox",
    description: "Update your applications from job emails.",
    group: "inbox",
  },
  {
    key: "chat",
    href: "/chat",
    label: "Copilot Chat",
    description: "Ask questions and make changes by chat.",
    group: "inbox",
  },
  {
    key: "memory",
    href: "/memory",
    label: "Memory",
    description: "What I know about you: profile, documents, facts and writing rules.",
    group: "memory",
  },
  {
    key: "help",
    href: "/help",
    label: "Help",
    description: "How Job-Copilot works.",
    group: "footer",
  },
  {
    key: "settings",
    href: "/settings",
    label: "Settings",
    description: "Account, model and usage.",
    group: "footer",
  },
];

export function navItem(key: NavKey): NavItem {
  const item = NAV_ITEMS.find((candidate) => candidate.key === key);
  if (!item) throw new Error(`unknown nav item ${key}`);
  return item;
}

/**
 * The nav item for the page at `pathname` (+ `search`, e.g. "?stage=interview"): a temporary
 * item only on its exact address, otherwise the item whose page contains `pathname`.
 */
export function activeNavKey(pathname: string, search = ""): NavKey | null {
  // A practice session lives under its job, but belongs to Interview prep.
  if (/^\/board\/\d+\/interview\/?$/.test(pathname)) return "interview";
  const query = new URLSearchParams(search);
  for (const item of NAV_ITEMS) {
    if (!item.temporary) continue;
    const [path, itemSearch = ""] = item.href.split("?");
    if (!itemSearch || pathname !== path) continue;
    const wanted = new URLSearchParams(itemSearch);
    if ([...wanted].every(([name, value]) => query.get(name) === value)) return item.key;
  }
  const match = NAV_ITEMS.find((item) => !item.temporary && isActivePath(pathname, item.href));
  return match?.key ?? null;
}

/** True when `pathname` is the nav item's page or a page below it. */
export function isActivePath(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
