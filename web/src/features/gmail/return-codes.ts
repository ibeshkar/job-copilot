// What: reads the outcome Google's sign-in leaves in the page address
//       (`/gmail?gmail=connected` or `/gmail?gmail=error&reason=<code>`) and turns it into
//       fixed sentences.
// Why: the address can be typed or forged by anyone, so nothing from it is ever shown. A
//      known code selects one of the texts below; anything else gets the general text.
// Used by: src/app/(app)/gmail/page.tsx (parsing, on the server), ReturnNotice.tsx.

export const RETURN_REASONS = [
  "gmail_oauth_denied",
  "gmail_oauth_state_invalid",
  "gmail_scope_mismatch",
  "gmail_account_mismatch",
  "gmail_oauth_failed",
  "gmail_not_configured",
  "gmail_token_key_missing",
  "gmail_api_disabled",
  "gmail_unavailable",
] as const;

export type ReturnReason = (typeof RETURN_REASONS)[number] | "unknown";

export type ReturnOutcome = { kind: "connected" } | { kind: "error"; reason: ReturnReason };

type ParamValue = string | string[] | undefined;

function first(value: ParamValue): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/** The outcome in the page's query parameters, or null when there is none. */
export function parseReturnOutcome(
  params: Record<string, ParamValue> | URLSearchParams,
): ReturnOutcome | null {
  const read = (name: string): string | undefined =>
    params instanceof URLSearchParams ? (params.get(name) ?? undefined) : first(params[name]);
  const outcome = read("gmail");
  if (outcome === "connected") return { kind: "connected" };
  if (outcome !== "error") return null;
  const reason = read("reason");
  const known = (RETURN_REASONS as readonly string[]).includes(reason ?? "");
  return { kind: "error", reason: known ? (reason as ReturnReason) : "unknown" };
}

export interface ReturnMessage {
  title: string;
  message: string;
  /** True when the administrator, not the user, has to act. */
  setup: boolean;
}

const NOT_SET_UP: ReturnMessage = {
  title: "Gmail isn't set up on this server",
  message:
    "The sign-in could not be completed because the server's Gmail setup is incomplete. The administrator has to finish it; nothing was connected.",
  setup: true,
};

const ERROR_MESSAGES: Record<ReturnReason, ReturnMessage> = {
  gmail_oauth_denied: {
    title: "Gmail was not connected",
    message:
      "You did not allow the access on Google's screen, so nothing was connected and nothing was read. You can connect whenever you like.",
    setup: false,
  },
  gmail_oauth_state_invalid: {
    title: "That sign-in is no longer valid",
    message:
      "The Gmail sign-in expired (it is valid for ten minutes) or was started in another browser session. Nothing was connected. Please start again from “Connect Gmail”.",
    setup: false,
  },
  gmail_scope_mismatch: {
    title: "Google granted a different access",
    message:
      "Job-Copilot needs exactly read-only Gmail access. What Google granted was different, so it was discarded. Please connect again and leave the read-only permission ticked on Google's screen.",
    setup: false,
  },
  gmail_account_mismatch: {
    title: "A different Gmail address was connected before",
    message:
      "Imported data from the earlier address is still stored. Delete the imported data first, then connect the new address.",
    setup: false,
  },
  gmail_oauth_failed: {
    title: "Connecting Gmail didn't work",
    message:
      "Google did not complete the sign-in. Nothing was connected. Please start again from “Connect Gmail”.",
    setup: false,
  },
  gmail_not_configured: NOT_SET_UP,
  gmail_token_key_missing: NOT_SET_UP,
  gmail_api_disabled: {
    title: "The Gmail API is switched off for this server",
    message:
      "The administrator has to enable the Gmail API in the server's Google Cloud project. Nothing was connected.",
    setup: true,
  },
  gmail_unavailable: {
    title: "Google didn't respond",
    message: "The sign-in could not be finished in time. Nothing was connected. Please try again.",
    setup: false,
  },
  unknown: {
    title: "Connecting Gmail didn't work",
    message: "Nothing was connected. Please start again from “Connect Gmail”.",
    setup: false,
  },
};

export const CONNECTED_MESSAGE: ReturnMessage = {
  title: "Gmail is connected",
  message:
    "Nothing has been imported yet. Choose the period below and preview what an import would do.",
  setup: false,
};

/** The fixed text for an outcome. Never contains anything from the address. */
export function returnMessage(outcome: ReturnOutcome): ReturnMessage {
  return outcome.kind === "connected" ? CONNECTED_MESSAGE : ERROR_MESSAGES[outcome.reason];
}
