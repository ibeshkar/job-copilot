// @vitest-environment node
import { describe, expect, it } from "vitest";

import { buildCsp, createNonce } from "./csp";

describe("buildCsp", () => {
  const production = buildCsp({ nonce: "abc123", isDevelopment: false });

  it("allows scripts only from this origin with the nonce", () => {
    expect(production).toContain("script-src 'self' 'nonce-abc123' 'strict-dynamic';");
    expect(production).not.toContain("unsafe-eval");
    const scriptSrc = production.split("; ").find((d) => d.startsWith("script-src"));
    expect(scriptSrc).not.toContain("unsafe-inline");
  });

  it("forbids framing, plugins and foreign form targets", () => {
    expect(production).toContain("frame-ancestors 'none'");
    expect(production).toContain("object-src 'none'");
    expect(production).toContain("form-action 'self'");
    expect(production).toContain("base-uri 'self'");
  });

  it("names no other origin", () => {
    expect(production).not.toMatch(/https?:\/\//);
    expect(production).toContain("connect-src 'self';");
  });

  it("adds eval and websockets only in development", () => {
    const development = buildCsp({ nonce: "abc123", isDevelopment: true });
    expect(development).toContain("'unsafe-eval'");
    expect(development).toContain("connect-src 'self' ws: wss:");
  });
});

describe("createNonce", () => {
  it("returns a different value each time", () => {
    expect(createNonce()).not.toBe(createNonce());
    expect(createNonce()).toMatch(/^[A-Za-z0-9+/=]{20,}$/);
  });
});
