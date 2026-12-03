// What: route names, the navigation list, and the rules for "where to go after sign-in".
// Why: the server-side proxy (src/proxy.ts), the auth pages and the shell must agree on which
//      paths are public and which `next` targets are safe to redirect to.

export const SESSION_COOKIE = "jc_session";
export const LOGIN_PATH = "/login";
export const REGISTER_PATH = "/register";
export const HOME_PATH = "/board";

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

export interface NavItem {
  href: string;
  label: string;
  /** One line shown under the page title and in the empty state. */
  description: string;
}

/** The main navigation, in the order of the job seeker's journey. */
export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/board", label: "Board", description: "Every application and where it stands." },
  { href: "/jobs", label: "Jobs", description: "Search live job sources and save roles." },
  {
    href: "/cv",
    label: "ATS CV review",
    description: "Check how a CV survives automated parsing.",
  },
  { href: "/chat", label: "Copilot chat", description: "Ask questions and make changes by chat." },
  {
    href: "/gmail",
    label: "Gmail tracking",
    description: "Update the board from application emails.",
  },
  {
    href: "/memory",
    label: "What I know about you",
    description: "Your profile, documents, facts and writing rules.",
  },
  { href: "/help", label: "Help", description: "How Job-Copilot works." },
  { href: "/settings", label: "Settings", description: "Account, model and usage." },
];

/** True when `pathname` is the nav item's page or a page below it. */
export function isActivePath(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
