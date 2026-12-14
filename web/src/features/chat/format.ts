// What: pure helpers for the chat page: how an exact URL is split for display, how tool
//       arguments are summarised, what a tool result says about its outcome, and how a failed
//       turn is explained from its error code.
// Why: these decide what the user reads on the approval card and in the tool list, so they
//      are plain functions with tests. Nothing here builds a link or changes a URL: the URL
//      on the approval card is shown character for character as the server reported it.
// Used by: ApprovalCard, ToolUseList, Conversation.

import { BOARD_STAGES, type BoardStage } from "@/theme";

// ---------------------------------------------------------------- the exact URL

/** Characters a reader cannot see (or that reorder text). Shown as "⟦U+XXXX⟧" instead. */
// Written as escapes so that this file itself contains no invisible characters.
const HIDDEN_CHARACTERS =
  /[\u0000-\u0020\u007F-\u00A0\u00AD\u061C\u200B-\u200F\u2028-\u202F\u2060-\u2069\uFEFF]/g;

export interface UrlParts {
  /** Everything before the host: the scheme, "://", and a user-name part if there is one. */
  before: string;
  /** The site the request would go to (without the port). Empty if none was found. */
  host: string;
  /** Everything after the host: port, path, query, fragment. */
  after: string;
}

export interface UrlDisplay extends UrlParts {
  /** The address with hidden characters made visible. `before + host + after`. */
  text: string;
  /** Things the user should notice before approving. */
  cautions: string[];
}

function showHidden(text: string): string {
  return text.replace(
    HIDDEN_CHARACTERS,
    (character) =>
      `⟦U+${(character.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}⟧`,
  );
}

/**
 * Splits an address into the part before the host, the host, and the rest — by position in
 * the string, without normalising anything, so the three parts joined are the input again.
 */
export function splitUrl(url: string): UrlParts {
  const match = /^([a-z][a-z0-9+.-]*:\/\/)([^/?#]*)(.*)$/is.exec(url);
  if (!match) return { before: url, host: "", after: "" };
  const [, scheme = "", authority = "", rest = ""] = match;
  const at = authority.lastIndexOf("@");
  const userInfo = at >= 0 ? authority.slice(0, at + 1) : "";
  const hostPort = at >= 0 ? authority.slice(at + 1) : authority;
  // "[::1]:8080" (IPv6) keeps its brackets; otherwise the port starts at the last colon.
  const portMatch = /^(\[[^\]]*\]|[^:]*)(:.*)?$/s.exec(hostPort);
  const host = portMatch?.[1] ?? hostPort;
  const port = portMatch?.[2] ?? "";
  return { before: scheme + userInfo, host, after: port + rest };
}

/** How the approval card shows the address the copilot wants to open. */
export function describeUrl(url: string): UrlDisplay {
  const parts = splitUrl(url);
  const cautions: string[] = [];
  if (url.replace(HIDDEN_CHARACTERS, "") !== url) {
    cautions.push(
      "This address contains characters you cannot normally see. They are written out as ⟦U+…⟧.",
    );
  }
  if (!parts.host) {
    cautions.push("This does not look like a complete web address.");
  } else {
    if (/^http:\/\//i.test(parts.before)) {
      cautions.push("This address is not encrypted (http, not https).");
    }
    if (parts.before.includes("@")) {
      cautions.push(
        `The part before “@” is a user name, not the site. The site is ${showHidden(parts.host)}.`,
      );
    }
    if (/^\[.*\]$/.test(parts.host) || /^\d{1,3}(\.\d{1,3}){3}$/.test(parts.host)) {
      cautions.push("The site is a numeric address, not a name.");
    }
    if (/(^|\.)xn--/i.test(parts.host) || /[^\u0000-\u007F]/.test(parts.host)) {
      cautions.push(
        "The site name contains non-English or encoded letters. Check that it is the site you expect.",
      );
    }
  }
  const before = showHidden(parts.before);
  const host = showHidden(parts.host);
  const after = showHidden(parts.after);
  return { before, host, after, text: before + host + after, cautions };
}

/** The approval summary without the address at its end (the card shows the address itself). */
export function summaryWithoutUrl(summary: string, url: string): string {
  const text = summary.trim();
  if (!url || !text.endsWith(url)) return text;
  return text
    .slice(0, text.length - url.length)
    .replace(/[:\s]+$/, "")
    .trim();
}

// ---------------------------------------------------------------- tool arguments

export type JsonValue = unknown;

export interface ArgEntry {
  name: string;
  value: string;
}

const ARG_VALUE_MAX_CHARS = 300;

function argValue(value: JsonValue): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return null;
  }
}

/** A tool's arguments as name/value pairs of plain text. Empty values are left out. */
export function argEntries(args: Record<string, JsonValue> | null | undefined): ArgEntry[] {
  const entries: ArgEntry[] = [];
  for (const [name, raw] of Object.entries(args ?? {})) {
    const text = argValue(raw);
    if (text === null || text === "") continue;
    const value =
      text.length > ARG_VALUE_MAX_CHARS ? `${text.slice(0, ARG_VALUE_MAX_CHARS).trimEnd()}…` : text;
    entries.push({ name: name.replace(/_/g, " "), value });
  }
  return entries;
}

// Names of arguments that are internal references ("job id", "thread ids"), not words.
const ID_ARG = /(^|[\s_])ids?$/i;

/**
 * The arguments worth reading in the tool details: words the copilot asked for (a company,
 * a city, a query, a link). Internal ids, true/false switches ("refresh: false"), numbers
 * and nested objects are left out; the approval card still shows every argument it needs.
 */
export function readableArgEntries(args: Record<string, JsonValue> | null | undefined): ArgEntry[] {
  const readable: Record<string, JsonValue> = {};
  for (const [name, value] of Object.entries(args ?? {})) {
    if (typeof value === "string" && !ID_ARG.test(name)) readable[name] = value;
  }
  return argEntries(readable);
}

/** One line for the tool's header, e.g. `company: Lumen Health · city: Berlin`. */
export function argSummary(args: Record<string, JsonValue> | null | undefined): string {
  return argEntries(args)
    .map((entry) => `${entry.name}: ${entry.value}`)
    .join(" · ");
}

// ---------------------------------------------------------------- tool results

export type ToolOutcome = "done" | "not_done" | "declined" | "waiting" | "running" | "no_result";

export interface ToolResultView {
  outcome: ToolOutcome;
  /** Short status text shown beside the tool's name. */
  status: string;
  /** The result, or the reason it was not carried out. Plain text. */
  text: string;
}

// Fixed sentences the server writes as a tool result (app/agent/copilot_graph.py).
const TOOL_ERROR_PREFIX = /^(Tool error|Error):\s*/;
const DECLINED_PREFIXES = ["The user declined this action", "Not run, because the user declined"];

export interface ToolResultContext {
  /** The tool belongs to the newest answer and an approval card is open. */
  awaitingApproval?: boolean;
  /** The tool belongs to the newest answer and a run is working. */
  running?: boolean;
}

/**
 * What a tool's result means. The API reports results as text only; a refusal or a failure
 * starts with "Tool error:" (written by the server, not by the tool's source).
 */
export function describeToolResult(
  result: string | null | undefined,
  context: ToolResultContext = {},
): ToolResultView {
  const text = (result ?? "").trim();
  if (!text) {
    if (context.awaitingApproval) {
      return { outcome: "waiting", status: "Waiting for your decision", text: "" };
    }
    if (context.running) return { outcome: "running", status: "Working", text: "" };
    return { outcome: "no_result", status: "No result", text: "" };
  }
  if (DECLINED_PREFIXES.some((prefix) => text.startsWith(prefix))) {
    return { outcome: "declined", status: "Declined by you", text: "You declined this action." };
  }
  if (TOOL_ERROR_PREFIX.test(text)) {
    return {
      outcome: "not_done",
      status: "Not carried out",
      text: text.replace(TOOL_ERROR_PREFIX, ""),
    };
  }
  return { outcome: "done", status: "Done", text };
}

// ---------------------------------------------------------------- board changes

export function asBoardStage(value: unknown): BoardStage | null {
  if (typeof value !== "string") return null;
  const lower = value.trim().toLowerCase();
  return (BOARD_STAGES as readonly string[]).includes(lower) ? (lower as BoardStage) : null;
}

export function asJobId(value: unknown): number | null {
  if (typeof value === "number" && Number.isInteger(value) && value > 0) return value;
  if (typeof value === "string" && /^[1-9]\d{0,9}$/.test(value.trim())) {
    return Number(value.trim());
  }
  return null;
}

// ---------------------------------------------------------------- failed turns

export interface FailureExplanation {
  /** What happened, in one sentence. */
  what: string;
  /** What to do when the answer cannot simply be continued. */
  otherwise: string;
}

const FAILURES: Record<string, FailureExplanation> = {
  budget_exceeded: {
    what: "This answer reached the limit for one answer (model calls, tokens, cost or time) and was stopped.",
    otherwise: "Ask a narrower question, or split it into two messages.",
  },
  deadline_exceeded: {
    what: "This answer took longer than allowed and was stopped.",
    otherwise: "Send the message again, or ask a narrower question.",
  },
  ai_service_unavailable: {
    what: "The AI service did not answer.",
    otherwise: "Wait a moment and send the message again.",
  },
  ai_rate_limited: {
    what: "The AI service is limiting requests right now.",
    otherwise: "Wait a moment and send the message again.",
  },
  ai_output_invalid: {
    what: "The AI service sent an answer that could not be used.",
    otherwise: "Send the message again.",
  },
  ai_output_truncated: {
    what: "The AI service's answer was cut off.",
    otherwise: "Ask for a shorter answer.",
  },
  ai_refused: {
    what: "The AI service declined to answer this message.",
    otherwise: "Try different wording.",
  },
  ai_request_rejected: {
    what: "The AI service rejected this request.",
    otherwise: "Try a shorter or differently worded message.",
  },
  configuration_error: {
    what: "No AI model is set up on this server.",
    otherwise:
      "Ask the person who runs this server to configure a model, then send the message again.",
  },
  ai_auth_failed: {
    what: "The AI service rejected this server's key.",
    otherwise: "Ask the person who runs this server to check the key.",
  },
  model_configuration_error: {
    what: "The configured AI model cannot be used for this.",
    otherwise: "Ask the person who runs this server to check the model setting.",
  },
  input_blocked: {
    what: "This message could not be processed.",
    otherwise: "Check the message and send it again.",
  },
  fetch_failed: {
    what: "The page could not be read.",
    otherwise: "Paste the text of the job posting instead of the link.",
  },
  interrupted: {
    what: "The answer was interrupted before it finished.",
    otherwise: "Send the message again.",
  },
  busy: {
    what: "The copilot was still working on an earlier step.",
    otherwise: "Wait for it to finish, then send the message again.",
  },
};

const DEFAULT_FAILURE: FailureExplanation = {
  what: "The answer did not finish.",
  otherwise: "Send the message again.",
};

/** A failed turn, explained from the run's error code. The server's message is shown too. */
export function explainFailure(code: string | null | undefined): FailureExplanation {
  return (code ? FAILURES[code] : undefined) ?? DEFAULT_FAILURE;
}

export const KEPT_NOTE = "Your message and every finished step are saved.";

// ---------------------------------------------------------------- dates

export function formatWhen(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    date,
  );
}
