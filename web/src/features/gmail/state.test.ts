import { describe, expect, it } from "vitest";

import { connectMode, isImportedState, isSetupErrorCode, pageState } from "./state";
import { connectedStatus, importedStatus, makeStatus } from "./test-utils";

describe("pageState: which view a GmailStatusOut asks for", () => {
  it("not connected, and the Google sign-in is configured", () => {
    expect(pageState(makeStatus({ configured: true }), false)).toBe("not_connected");
  });

  it("not configured: no mailbox and no way to connect one on this server", () => {
    const status = makeStatus({ configured: false, missing_settings: ["GOOGLE_CLIENT_ID"] });
    expect(pageState(status, false)).toBe("not_configured");
  });

  it("offline mode connects the sample mailbox even though Google is not configured", () => {
    const status = makeStatus({ configured: false, offline_mode: true, fixture_available: true });
    expect(pageState(status, true)).toBe("not_connected");
    expect(connectMode(status, true)).toBe("fixture");
  });

  it("connected, nothing imported yet", () => {
    expect(pageState(connectedStatus(), false)).toBe("connected_not_imported");
  });

  it("imported", () => {
    expect(pageState(importedStatus(), false)).toBe("imported");
  });

  it("syncing: imported while a sync runs", () => {
    expect(pageState(importedStatus({ syncing: true, active_run_id: "r1" }), false)).toBe(
      "syncing",
    );
  });

  it("a sync flag before the import does not skip the import view", () => {
    expect(pageState(connectedStatus({ syncing: true }), false)).toBe("connected_not_imported");
  });

  it("reconnect needed wins over everything else", () => {
    const status = importedStatus({
      state: "reconnect_needed",
      connected: false,
      reconnect_needed: true,
      next_sync_at: null,
    });
    expect(pageState(status, false)).toBe("reconnect_needed");
    expect(pageState({ ...status, configured: false }, false)).toBe("reconnect_needed");
  });

  it("disconnected: a mailbox was connected before; `imported` may still be true", () => {
    const status = importedStatus({ state: "disconnected", connected: false, next_sync_at: null });
    expect(pageState(status, false)).toBe("disconnected");
  });

  it("disconnected on a server that can no longer connect is 'not configured'", () => {
    const status = makeStatus({ state: "disconnected", configured: false });
    expect(pageState(status, false)).toBe("not_configured");
  });
});

describe("connectMode", () => {
  it("uses Google when configured and not offline", () => {
    expect(connectMode(makeStatus({ configured: true }), false)).toBe("google");
  });

  it("never offers Google in offline mode", () => {
    const status = makeStatus({ configured: true, offline_mode: true, fixture_available: false });
    expect(connectMode(status, true)).toBe("unavailable");
  });

  it("is unavailable when nothing is configured", () => {
    expect(connectMode(makeStatus({ configured: false }), false)).toBe("unavailable");
  });
});

describe("helpers", () => {
  it("isImportedState is true for the views with Sync now", () => {
    expect(isImportedState("imported")).toBe(true);
    expect(isImportedState("syncing")).toBe(true);
    expect(isImportedState("connected_not_imported")).toBe(false);
    expect(isImportedState("reconnect_needed")).toBe(false);
    expect(isImportedState("disconnected")).toBe(false);
  });

  it("recognises the 'server is not set up' error codes", () => {
    expect(isSetupErrorCode("gmail_not_configured")).toBe(true);
    expect(isSetupErrorCode("gmail_token_key_missing")).toBe(true);
    expect(isSetupErrorCode("gmail_api_disabled")).toBe(true);
    expect(isSetupErrorCode("gmail_oauth_failed")).toBe(false);
    expect(isSetupErrorCode(null)).toBe(false);
  });
});
