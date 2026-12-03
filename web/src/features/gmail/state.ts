// What: which of the page's views a `GmailStatusOut` asks for.
// Why: one pure function decides the view, so "what is the first action here?" has one
//      answer per state and is easy to test.
// Used by: GmailView.tsx.

import type { GmailStatus } from "./types";

export type GmailPageState =
  /** No mailbox, and this server cannot connect one (the administrator has to set it up). */
  | "not_configured"
  /** No mailbox yet: explain, then connect. */
  | "not_connected"
  /** A mailbox was disconnected: explain and connect again; stored data may remain. */
  | "disconnected"
  /** Google no longer accepts the saved access: explain, then reconnect. */
  | "reconnect_needed"
  /** Connected; nothing imported yet: choose the period, preview, import. */
  | "connected_not_imported"
  /** Connected and imported: status, Sync now, review queue, timeline. */
  | "imported"
  /** As "imported", while a sync is running. */
  | "syncing";

/** How a mailbox can be connected on this server right now. */
export type ConnectMode = "google" | "fixture" | "unavailable";

/**
 * Offline mode connects the built-in sample mailbox and never Google; otherwise the Google
 * sign-in must be configured on the server.
 */
export function connectMode(status: GmailStatus, offlineMode: boolean): ConnectMode {
  if (offlineMode) return status.fixture_available ? "fixture" : "unavailable";
  return status.configured ? "google" : "unavailable";
}

export function pageState(status: GmailStatus, offlineMode: boolean): GmailPageState {
  if (status.state === "reconnect_needed") return "reconnect_needed";
  if (status.state === "connected") {
    if (!status.imported) return "connected_not_imported";
    return status.syncing ? "syncing" : "imported";
  }
  if (connectMode(status, offlineMode) === "unavailable") return "not_configured";
  return status.state === "disconnected" ? "disconnected" : "not_connected";
}

/** True for the two views that show the sync status, the review queue and the timeline. */
export function isImportedState(state: GmailPageState): boolean {
  return state === "imported" || state === "syncing";
}

/** Error codes that mean "the server is not set up for Gmail" (not the user's fault). */
const SETUP_ERROR_CODES = new Set([
  "gmail_not_configured",
  "gmail_token_key_missing",
  "gmail_api_disabled",
]);

export function isSetupErrorCode(code: string | null | undefined): boolean {
  return typeof code === "string" && SETUP_ERROR_CODES.has(code);
}
