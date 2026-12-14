import { describe, expect, it } from "vitest";

import {
  activeNavKey,
  isActivePath,
  isPublicPath,
  loginUrl,
  NAV_ITEMS,
  navItem,
  safeNextPath,
} from "./routes";

describe("isPublicPath", () => {
  it("allows only the sign-in and sign-up pages", () => {
    expect(isPublicPath("/login")).toBe(true);
    expect(isPublicPath("/register")).toBe(true);
    expect(isPublicPath("/board")).toBe(false);
    expect(isPublicPath("/login/extra")).toBe(false);
  });

  it("opens the component gallery only in development", () => {
    expect(isPublicPath("/dev/components")).toBe(false);
    expect(isPublicPath("/dev/components", true)).toBe(true);
    expect(isPublicPath("/developer", true)).toBe(false);
  });
});

describe("safeNextPath", () => {
  it("keeps a path on this site, with its query and hash", () => {
    expect(safeNextPath("/jobs/3?tab=fit#evidence")).toBe("/jobs/3?tab=fit#evidence");
  });

  it.each([
    ["missing", null],
    ["empty", ""],
    ["absolute URL", "https://evil.example/board"],
    ["protocol-relative URL", "//evil.example/board"],
    ["backslash trick", "/\\evil.example"],
    ["javascript URL", "javascript:alert(1)"],
    ["relative path", "board"],
    ["control character", "/board\n/x"],
    ["sign-in page (redirect loop)", "/login?next=/login"],
    ["root", "/"],
    ["API path", "/api/v1/auth/logout"],
  ])("falls back for %s", (_name, value) => {
    expect(safeNextPath(value)).toBe("/overview");
  });
});

describe("loginUrl", () => {
  it("encodes the page to return to", () => {
    expect(loginUrl("/jobs/3?tab=fit")).toBe("/login?next=%2Fjobs%2F3%3Ftab%3Dfit");
  });

  it("drops an unsafe or pointless target", () => {
    expect(loginUrl("https://evil.example")).toBe("/login");
    expect(loginUrl("/login")).toBe("/login");
    expect(loginUrl(undefined)).toBe("/login");
  });
});

describe("isActivePath", () => {
  it("matches the page and pages below it, not a longer sibling name", () => {
    expect(isActivePath("/jobs", "/jobs")).toBe(true);
    expect(isActivePath("/jobs/3", "/jobs")).toBe(true);
    expect(isActivePath("/jobs-archive", "/jobs")).toBe(false);
  });
});

describe("activeNavKey", () => {
  it("marks the page that contains the address, nested pages included", () => {
    expect(activeNavKey("/board")).toBe("applications");
    expect(activeNavKey("/board/12")).toBe("applications");
    expect(activeNavKey("/jobs/sources")).toBe("jobs");
    expect(activeNavKey("/cv/3")).toBe("cv");
    expect(activeNavKey("/gmail")).toBe("inbox");
    expect(activeNavKey("/welcome")).toBeNull();
  });

  it("Overview and Interview prep are pages of their own; a practice session is Interview prep", () => {
    expect(navItem("overview").href).toBe("/overview");
    expect(navItem("interview").href).toBe("/interview");
    expect(NAV_ITEMS.some((item) => item.temporary)).toBe(false);
    expect(activeNavKey("/overview")).toBe("overview");
    expect(activeNavKey("/interview")).toBe("interview");
    expect(activeNavKey("/board/12/interview")).toBe("interview");
    expect(activeNavKey("/board", "?stage=interview")).toBe("applications");
  });

  it("lists every main page once, with unique labels", () => {
    const labels = NAV_ITEMS.map((item) => item.label);
    expect(new Set(labels).size).toBe(labels.length);
    expect(labels).toEqual([
      "Overview",
      "Find jobs",
      "Applications",
      "CV Studio",
      "Interview prep",
      "Inbox",
      "Copilot Chat",
      "Memory",
      "Help",
      "Settings",
    ]);
  });
});
