import { describe, expect, it } from "vitest";

import {
  CONNECTED_MESSAGE,
  parseReturnOutcome,
  RETURN_REASONS,
  returnMessage,
} from "./return-codes";

describe("parseReturnOutcome", () => {
  it("returns null without the gmail parameter", () => {
    expect(parseReturnOutcome({})).toBeNull();
    expect(parseReturnOutcome({ reason: "gmail_oauth_denied" })).toBeNull();
    expect(parseReturnOutcome({ gmail: "something" })).toBeNull();
  });

  it("reads a successful return", () => {
    expect(parseReturnOutcome({ gmail: "connected" })).toEqual({ kind: "connected" });
    expect(parseReturnOutcome(new URLSearchParams("gmail=connected"))).toEqual({
      kind: "connected",
    });
  });

  it("maps every known error code to itself", () => {
    for (const reason of RETURN_REASONS) {
      expect(parseReturnOutcome({ gmail: "error", reason })).toEqual({ kind: "error", reason });
    }
  });

  it("maps a missing or unknown code to 'unknown'", () => {
    expect(parseReturnOutcome({ gmail: "error" })).toEqual({ kind: "error", reason: "unknown" });
    expect(parseReturnOutcome({ gmail: "error", reason: "<script>alert(1)</script>" })).toEqual({
      kind: "error",
      reason: "unknown",
    });
    expect(parseReturnOutcome({ gmail: "error", reason: "toString" })).toEqual({
      kind: "error",
      reason: "unknown",
    });
  });

  it("uses the first value when a parameter is repeated", () => {
    expect(
      parseReturnOutcome({ gmail: ["error", "connected"], reason: ["gmail_scope_mismatch", "x"] }),
    ).toEqual({ kind: "error", reason: "gmail_scope_mismatch" });
  });
});

describe("returnMessage", () => {
  it("explains the known codes in plain words", () => {
    expect(returnMessage({ kind: "error", reason: "gmail_oauth_denied" }).message).toContain(
      "did not allow the access",
    );
    expect(returnMessage({ kind: "error", reason: "gmail_oauth_state_invalid" }).message).toContain(
      "expired",
    );
    expect(returnMessage({ kind: "error", reason: "gmail_scope_mismatch" }).message).toContain(
      "read-only",
    );
    expect(returnMessage({ kind: "error", reason: "gmail_account_mismatch" }).message).toContain(
      "Delete the imported data first",
    );
  });

  it("marks setup problems as the administrator's", () => {
    expect(returnMessage({ kind: "error", reason: "gmail_not_configured" }).setup).toBe(true);
    expect(returnMessage({ kind: "error", reason: "gmail_token_key_missing" }).setup).toBe(true);
    expect(returnMessage({ kind: "error", reason: "gmail_api_disabled" }).setup).toBe(true);
    expect(returnMessage({ kind: "error", reason: "gmail_oauth_denied" }).setup).toBe(false);
  });

  it("has a text for every reason, and none of them contains a code", () => {
    for (const reason of [...RETURN_REASONS, "unknown"] as const) {
      const text = returnMessage({ kind: "error", reason });
      expect(text.title.length).toBeGreaterThan(5);
      expect(text.message.length).toBeGreaterThan(20);
      expect(`${text.title} ${text.message}`).not.toMatch(/gmail_[a-z_]+/);
    }
  });

  it("says that nothing was imported yet after a successful sign-in", () => {
    expect(returnMessage({ kind: "connected" })).toBe(CONNECTED_MESSAGE);
    expect(CONNECTED_MESSAGE.message).toContain("Nothing has been imported yet");
  });
});
