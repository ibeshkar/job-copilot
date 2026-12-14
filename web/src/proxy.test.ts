// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { config, proxy } from "./proxy";

const ORIGIN = "https://app.example";

function request(path: string, cookie?: string): NextRequest {
  return new NextRequest(`${ORIGIN}${path}`, { headers: cookie ? { cookie } : {} });
}

describe("proxy: session check", () => {
  it("sends a visitor without a session cookie to sign-in and remembers the page", () => {
    const response = proxy(request("/jobs/3?tab=fit"));
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(`${ORIGIN}/login?next=%2Fjobs%2F3%3Ftab%3Dfit`);
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("lets the sign-in pages through without a session (no redirect loop)", () => {
    for (const path of ["/login", "/register", "/login?next=%2Fboard"]) {
      const response = proxy(request(path));
      expect(response.headers.get("location"), path).toBeNull();
    }
  });

  it("lets a visitor with a session cookie through, also on the sign-in page", () => {
    // The cookie may be stale: only the API can tell. Redirecting /login -> /board here
    // would loop with the API's 401 -> /login.
    for (const path of ["/board", "/login"]) {
      const response = proxy(request(path, "jc_session=tok"));
      expect(response.headers.get("location"), path).toBeNull();
    }
  });

  it("sends / to the Overview or to sign-in", () => {
    expect(proxy(request("/")).headers.get("location")).toBe(`${ORIGIN}/login`);
    expect(proxy(request("/", "jc_session=tok")).headers.get("location")).toBe(
      `${ORIGIN}/overview`,
    );
  });

  it("treats an empty cookie value as signed out", () => {
    expect(proxy(request("/board", "jc_session=")).headers.get("location")).toContain("/login");
  });

  it("never redirects to another site, whatever the path looks like", () => {
    for (const path of ["//evil.example/x", "/\\evil.example", "/%2F%2Fevil.example"]) {
      const location = proxy(request(path)).headers.get("location");
      expect(location, path).not.toBeNull();
      expect(new URL(location!).origin, path).toBe(ORIGIN);
      expect(new URL(location!).pathname, path).toBe("/login");
    }
  });

  it("keeps the component gallery behind sign-in outside development", () => {
    expect(proxy(request("/dev/components")).headers.get("location")).toContain("/login");
  });
});

describe("proxy: Content-Security-Policy", () => {
  it("sets a policy with a fresh nonce on every page response", () => {
    const first = proxy(request("/login")).headers.get("content-security-policy") ?? "";
    const second = proxy(request("/login")).headers.get("content-security-policy") ?? "";
    expect(first).toContain("frame-ancestors 'none'");
    expect(first).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    expect(first).not.toContain("unsafe-eval");
    expect(first).not.toBe(second);
  });
});

describe("proxy: matcher", () => {
  const pattern = new RegExp(`^${config.matcher[0]}$`);

  it.each([
    "/board",
    "/login",
    "/jobs/3",
    "/jobs/a.b",
    "/report.pdf",
    "/api",
    "/apiary",
    "/jobs/icon.svg",
  ])("runs for the page path %s", (path) => {
    expect(pattern.test(path)).toBe(true);
  });

  it.each([
    "/api/v1/auth/me",
    "/_next/static/chunks/a.js",
    "/_next/image",
    "/favicon.ico",
    "/icon.svg",
    "/robots.txt",
  ])("does not run for %s", (path) => {
    expect(pattern.test(path)).toBe(false);
  });
});
