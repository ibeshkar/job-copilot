// The rules for company logos: the image address, and when the browser may ask at all.
import { describe, expect, it } from "vitest";

import { cleanLogoKey, isLogoDomain, logosAllowed, logoUrl } from "./logos";

describe("logoUrl", () => {
  it("asks Logo.dev for a retina WebP at the shown size, with a 404 for unknown logos", () => {
    const url = new URL(logoUrl("wellenreiter.de", "pk_test_123", 32));
    expect(url.origin).toBe("https://img.logo.dev");
    expect(url.pathname).toBe("/wellenreiter.de");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      token: "pk_test_123",
      size: "32",
      retina: "true",
      format: "webp",
      fallback: "404",
    });
  });
});

describe("isLogoDomain", () => {
  it.each(["acme.com", "acme.co.uk", "xn--bcher-kva.de", "nordlicht-mobility.com"])(
    "accepts %s",
    (domain) => expect(isLogoDomain(domain)).toBe(true),
  );
  it.each([null, undefined, "", "acme", "https://acme.com", "acme.com/x", "ACME.COM", "-a.com"])(
    "refuses %s",
    (domain) => expect(isLogoDomain(domain)).toBe(false),
  );
});

describe("cleanLogoKey", () => {
  it("keeps a publishable key and drops anything else", () => {
    expect(cleanLogoKey(" pk_AbC-123_xyz ")).toBe("pk_AbC-123_xyz");
    expect(cleanLogoKey("")).toBeNull();
    expect(cleanLogoKey(undefined)).toBeNull();
    expect(cleanLogoKey('pk_"><script>')).toBeNull();
    expect(cleanLogoKey("short")).toBeNull();
  });
});

describe("logosAllowed", () => {
  const on = { key: "pk_test_123", offline: false, preference: null } as const;

  it("is on with a key, online, and the user's default or yes", () => {
    expect(logosAllowed(on)).toBe(true);
    expect(logosAllowed({ ...on, preference: true })).toBe(true);
  });

  it("is off without a key, in offline mode, or with the switch off", () => {
    expect(logosAllowed({ ...on, key: null })).toBe(false);
    expect(logosAllowed({ ...on, offline: true })).toBe(false);
    expect(logosAllowed({ ...on, preference: false })).toBe(false);
  });

  it("is off while the mode or the user's switch is still unknown", () => {
    expect(logosAllowed({ ...on, offline: undefined })).toBe(false);
    expect(logosAllowed({ ...on, preference: undefined })).toBe(false);
  });
});
