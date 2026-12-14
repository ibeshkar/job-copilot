// What: the Inbox's pure helpers: which tab and update the address names, how a row is named
//       and timed, its status chip, the "Open in Gmail" address, the interview time in its own
//       zone, the client-side search, and the link to one alert's listings in Find jobs.
// Why: kept out of the components so each rule has a unit test (inbox.test.ts).
// Used by: InboxView.tsx, UpdateRow.tsx, EventCard.tsx.

import { plainText } from "./format";
import type { GmailUpdate } from "./types";

export const INBOX_TABS = ["all", "review", "alerts"] as const;
export type InboxTab = (typeof INBOX_TABS)[number];

export const INBOX_TAB_LABELS: Record<InboxTab, string> = {
  all: "All updates",
  review: "Needs review",
  alerts: "Job alerts",
};

/** `?tab=review` → "review"; anything else is the first tab. */
export function parseInboxTab(value: string | null | undefined): InboxTab {
  return (INBOX_TABS as readonly string[]).includes(value ?? "") ? (value as InboxTab) : "all";
}

/** `?update=message-12` / `alert-3`; anything else is "nothing chosen". */
export function parseUpdateParam(value: string | null | undefined): string | null {
  return value && /^(message|alert)-\d{1,12}$/.test(value) ? value : null;
}

/** The address with `name` set (or removed), keeping every other parameter. */
export function withParam(
  pathname: string,
  params: URLSearchParams | Readonly<URLSearchParams>,
  name: string,
  value: string | null,
): string {
  const next = new URLSearchParams(params.toString());
  if (value === null) next.delete(name);
  else next.set(name, value);
  const query = next.toString();
  return query ? `${pathname}?${query}` : pathname;
}

export type ChipTone = "green" | "amber" | "neutral" | "blue";

export interface StateChip {
  label: string;
  tone: ChipTone;
}

/** The row's status chip. Colour is never the only signal: the words say it too. */
export const STATE_CHIPS: Record<GmailUpdate["state"], StateChip> = {
  board_updated: { label: "Board updated", tone: "green" },
  needs_review: { label: "Needs review", tone: "amber" },
  job_alert: { label: "Job alert", tone: "neutral" },
  linked: { label: "Linked", tone: "blue" },
  dismissed: { label: "Dismissed", tone: "neutral" },
  undone: { label: "Change undone", tone: "neutral" },
};

/** Who the row is about: the employer (or the card's company, or the sender), or the portal. */
export function updateName(update: GmailUpdate): string {
  if (update.alert) return plainText(update.alert.portal_label, 80);
  const message = update.message;
  return (
    plainText(message?.employer, 80) ||
    plainText(update.job?.company, 80) ||
    plainText(message?.sender_name, 80) ||
    plainText(message?.sender_domain, 80) ||
    "Unknown sender"
  );
}

/** The logo's domain: the card's employer, else the sender's employer, else the portal. */
export function updateLogoDomain(update: GmailUpdate): string | null {
  if (update.alert) return update.alert.portal_domain ?? null;
  return update.job?.company_domain ?? update.message?.company_domain ?? null;
}

/** The short line under the name: what kind of message it is, or how many listings came. */
export function updateTypeLine(update: GmailUpdate): string {
  if (update.alert) {
    const count = update.alert.listing_count;
    return count === 1 ? "1 listing imported" : `${count} listings imported`;
  }
  return plainText(update.detected_type, 60);
}

const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
const SHORT_DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });
const SHORT_DAY_YEAR = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

function sameDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

/** "10:24" today, "Yesterday", "Dec 12" this year, "Dec 12, 2025" before (viewer's zone). */
export function rowTime(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  if (sameDay(date, now)) return TIME.format(date);
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (sameDay(date, yesterday)) return "Yesterday";
  return date.getFullYear() === now.getFullYear()
    ? SHORT_DAY.format(date)
    : SHORT_DAY_YEAR.format(date);
}

/** "Dec 13, 10:24" (viewer's zone), the time of the email in the detail. */
export function detailTime(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const day = date.getFullYear() === now.getFullYear() ? SHORT_DAY : SHORT_DAY_YEAR;
  return `${day.format(date)}, ${TIME.format(date)}`;
}

/**
 * The interview's start in the zone the email stated: "Dec 16 · 10:00 CET". An unknown zone
 * falls back to the viewer's own.
 */
export function formatInterviewTime(iso: string, timeZone: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  let zone: string | undefined = timeZone;
  try {
    new Intl.DateTimeFormat("en-GB", { timeZone: zone });
  } catch {
    zone = undefined;
  }
  const day = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: zone });
  const clock = new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: zone,
    timeZoneName: "short",
  });
  return `${day.format(date)} · ${clock.format(date)}`;
}

/** A matched phrase: "subject: einladung" → where it matched and the words themselves. */
export function signalParts(signal: string): { where: string | null; phrase: string } {
  const match = /^(subject|body|sender|from|header|headers):\s*(.+)$/i.exec(signal.trim());
  if (!match?.[1] || !match[2]) return { where: null, phrase: plainText(signal, 80) };
  return { where: match[1].toLowerCase(), phrase: plainText(match[2], 80) };
}

export interface SignalGroup {
  /** "In the subject", "In the email". */
  label: string;
  /** The rule phrases found there, each once, in the server's order. */
  phrases: string[];
}

const SIGNAL_PLACES: readonly { where: string; label: string }[] = [
  { where: "subject", label: "In the subject" },
  { where: "body", label: "In the email" },
];

/**
 * The matched rule phrases grouped by where they were found: "In the subject: …", "In the
 * email: …". The server sends the rules' own wording only (free words of the message are cut
 * to "…", app/gmail/classify.py); a signal without a known place is left out here too.
 */
export function groupSignals(signals: readonly string[] | null | undefined): SignalGroup[] {
  const groups: SignalGroup[] = [];
  for (const place of SIGNAL_PLACES) {
    const phrases: string[] = [];
    for (const signal of signals ?? []) {
      const { where, phrase } = signalParts(signal);
      if (where === place.where && phrase && !phrases.includes(phrase)) phrases.push(phrase);
    }
    if (phrases.length > 0) groups.push({ label: place.label, phrases });
  }
  return groups;
}

/** The detail's heading line: the company or sender first, the sender's domain second. */
export function senderLines(update: GmailUpdate): { name: string; domain: string | null } {
  if (update.alert) {
    return {
      name: `${plainText(update.alert.portal_label, 40)} job alerts`,
      domain: plainText(update.alert.portal_domain, 80) || null,
    };
  }
  const message = update.message;
  const domain = plainText(message?.sender_domain, 80) || null;
  const name =
    plainText(message?.employer, 80) ||
    plainText(update.job?.company, 80) ||
    plainText(message?.sender_name, 80) ||
    domain ||
    "Unknown sender";
  return { name, domain: domain && domain !== name ? domain : null };
}

/**
 * The thread in Gmail for the connected account. Gmail's own address format; `authuser`
 * picks the right account when several are signed in. Null without an account or thread.
 */
export function gmailThreadUrl(
  account: string | null | undefined,
  threadId: string | null | undefined,
): string | null {
  if (!account || !threadId || !/^[A-Za-z0-9_-]{1,64}$/.test(threadId)) return null;
  return `https://mail.google.com/mail/?authuser=${encodeURIComponent(account)}#all/${threadId}`;
}

/** The fallback: a Gmail search for the subject (the thread could not be addressed). */
export function gmailSearchUrl(
  account: string | null | undefined,
  subject: string | null | undefined,
): string | null {
  const words = plainText(subject, 150).replace(/"/g, "");
  if (!words) return null;
  const user = account ? `?authuser=${encodeURIComponent(account)}` : "";
  return `https://mail.google.com/mail/${user}#search/${encodeURIComponent(`subject:"${words}"`)}`;
}

/** Find jobs, saved and imported listings, showing exactly what one alert email brought. */
export function alertListingsHref(update: GmailUpdate): string {
  const alert = update.alert;
  if (!alert) return "/jobs?view=saved";
  if (alert.has_listing_ids) return `/jobs?view=saved&alert=${alert.import_id}`;
  // An import from before the listings were kept: that portal's imported alerts.
  return `/jobs?view=saved&source_kind=imported_alert&provider=${encodeURIComponent(alert.portal)}`;
}

/** The client-side search: every word must appear in the row's name, type, subject or sender. */
export function matchesSearch(update: GmailUpdate, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const message = update.message;
  const haystack = [
    updateName(update),
    updateTypeLine(update),
    update.detected_type,
    message?.subject,
    message?.sender_name,
    message?.sender_domain,
    message?.role,
    update.job?.title,
    update.job?.company,
    update.alert?.portal_label,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return words.every((word) => haystack.includes(word));
}
