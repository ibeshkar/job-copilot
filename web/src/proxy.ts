// What: runs before every page request (Next.js "proxy", formerly "middleware").
//       1. Sends visitors without a session cookie to /login (and remembers where they were
//          going), and "/" to the Overview or the sign-in page.
//       2. Sets the Content-Security-Policy with a per-request nonce.
// Why: the session cookie is HttpOnly and only the API can validate it, so this is a cheap
//      presence check that avoids flashing the app shell to signed-out visitors. The real check
//      is the API's 401 (handled by <AuthGuard> and the API client).
// Note: /api/* does not pass through here (see the matcher) — it is forwarded by
//       src/app/api/[...path]/route.ts.

import { NextResponse, type NextRequest } from "next/server";

import { HOME_PATH, LOGIN_PATH, SESSION_COOKIE, isPublicPath, loginUrl } from "@/lib/routes";
import { buildCsp, createNonce } from "@/server/csp";

const isDevelopment = process.env.NODE_ENV === "development";

function redirectTo(request: NextRequest, target: string): NextResponse {
  const response = NextResponse.redirect(new URL(target, request.url), 307);
  response.headers.set("Cache-Control", "no-store");
  return response;
}

export function proxy(request: NextRequest): NextResponse {
  const { pathname, search } = request.nextUrl;
  const hasSession = Boolean(request.cookies.get(SESSION_COOKIE)?.value);

  if (pathname === "/") {
    return redirectTo(request, hasSession ? HOME_PATH : LOGIN_PATH);
  }
  if (!hasSession && !isPublicPath(pathname, isDevelopment)) {
    return redirectTo(request, loginUrl(pathname + search));
  }

  const nonce = createNonce();
  const csp = buildCsp({ nonce, isDevelopment });
  const requestHeaders = new Headers(request.headers);
  // Next reads the nonce from this request header and puts it on its own inline scripts.
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    // Every page: everything except the API route, Next's own assets and the three public
    // files (icon, robots.txt). Other paths with a dot are NOT excluded — "/jobs/a.b" is a
    // page and must get the session check and the CSP.
    "/((?!api/|_next/static/|_next/image|favicon\\.ico$|icon\\.svg$|robots\\.txt$).*)",
  ],
};
