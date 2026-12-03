// What: turns the server's status (booleans) into the rows the settings page shows, and the
//       small rules of the tool switches.
// Why: "configured" and "usable right now" are different things, and offline mode changes
//      what they mean. The wording is decided here once and tested.
// Used by: SettingsView.tsx.

import type { ServerStatus, Tool } from "./api";

export type IntegrationState = "ready" | "limited" | "off";

export interface IntegrationRow {
  id: "ai" | "web_search" | "gmail" | "token_encryption" | "tracing";
  name: string;
  /** What the app uses it for. */
  purpose: string;
  state: IntegrationState;
  /** "Configured", "Not configured", … always shown as text. */
  stateLabel: string;
  /** A sentence about the state, when there is something to add. */
  note?: string;
  /** A page where the user can do something about it. */
  href?: string;
  hrefLabel?: string;
}

const STAND_IN_NOTE = "Offline mode: answered by built-in stand-ins, nothing is sent out.";

function capability(
  configured: boolean,
  available: boolean,
  offline: boolean,
): Pick<IntegrationRow, "state" | "stateLabel" | "note"> {
  if (offline && available) {
    return { state: "limited", stateLabel: "Offline stand-in", note: STAND_IN_NOTE };
  }
  if (configured && available) return { state: "ready", stateLabel: "Configured" };
  if (configured) {
    return {
      state: "limited",
      stateLabel: "Configured, not usable",
      note: "A key is set, but something it depends on is missing.",
    };
  }
  return { state: "off", stateLabel: "Not configured" };
}

/** In offline mode the server reports Gmail as usable because a sample mailbox stands in. */
function gmailState(status: ServerStatus): Pick<IntegrationRow, "state" | "stateLabel" | "note"> {
  if (status.offline_mode) {
    return {
      state: "limited",
      stateLabel: "Sample mailbox",
      note: "Offline mode: a synthetic mailbox with invented emails stands in; Google is not contacted.",
    };
  }
  if (status.gmail_configured) return { state: "ready", stateLabel: "Configured", note: undefined };
  return {
    state: "off",
    stateLabel: "Not configured",
    note: "The server has no Google sign-in set up, so a real mailbox can't be connected.",
  };
}

/** One row per integration, in the order a job seeker meets them. */
export function integrationRows(status: ServerStatus): IntegrationRow[] {
  const offline = status.offline_mode;
  return [
    {
      id: "ai",
      name: "AI model",
      purpose: "Fit analysis, drafts, interview practice, copilot chat and the help bot.",
      ...capability(status.ai_configured, status.ai_available, offline),
    },
    {
      id: "web_search",
      name: "Web search",
      purpose: "Company research and salary estimates.",
      ...capability(status.web_search_configured, status.web_search_available, offline),
    },
    {
      id: "gmail",
      name: "Gmail connection",
      purpose: "Reading application emails to update the board, after you connect your mailbox.",
      ...gmailState(status),
      href: "/gmail",
      hrefLabel: "Gmail tracking",
    },
    {
      id: "token_encryption",
      name: "Encryption of mailbox tokens",
      purpose: "Protects the access a connected mailbox grants while it is stored.",
      state: status.token_encryption_configured ? "ready" : "off",
      stateLabel: status.token_encryption_configured ? "Configured" : "Not configured",
    },
    {
      id: "tracing",
      name: "Activity tracing",
      purpose: "Sends technical traces of AI steps to the operator's monitoring service.",
      state: status.tracing_enabled ? "ready" : "off",
      stateLabel: status.tracing_enabled ? "On" : "Off",
    },
  ];
}

/** Tool labels arrive with a leading emoji (app/tools/registry.py); the web app shows words. */
export function toolLabel(label: string): string {
  const firstWord = label.search(/[\p{L}\p{N}]/u);
  return firstWord > 0 ? label.slice(firstWord).trim() : label.trim();
}

/** The names to save after one switch changed. Tools that are not available stay out. */
export function enabledAfterToggle(tools: readonly Tool[], name: string, on: boolean): string[] {
  return tools
    .filter((tool) => tool.available && (tool.name === name ? on : tool.enabled))
    .map((tool) => tool.name);
}

/** True when every available switch is at the server's default. */
export function toolsAtDefaults(tools: readonly Tool[]): boolean {
  return tools.every((tool) => !tool.available || tool.enabled === tool.default_enabled);
}

export function formatPrice(usdPerMillion: number | null | undefined): string {
  if (usdPerMillion === null || usdPerMillion === undefined) return "–";
  return `$${usdPerMillion.toFixed(2)}`;
}
