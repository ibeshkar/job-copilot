// What: how the Gmail page writes dates, periods and stages.
// Why: one format for every time on the page; a day ("2026-09-03") is never shifted by the
//      viewer's time zone.

import { sanitizeUntrustedText } from "@/lib/untrusted";
import { boardStageStyles, isBoardStage } from "@/theme/status";

const DATE_TIME = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });
const DAY_UTC = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** "20 Nov 2026, 11:30" in the viewer's time zone; "" for a missing or invalid value. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : DATE_TIME.format(date);
}

/** "3 Sept 2026" for an ISO day; the value itself when it is not one. */
export function formatDay(day: string | null | undefined): string {
  if (!day) return "";
  if (!ISO_DAY.test(day)) return day;
  const date = new Date(`${day}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? day : DAY_UTC.format(date);
}

/** The period a connected mailbox is limited to, in words. */
export function windowText(
  after: string | null | undefined,
  before: string | null | undefined,
): string {
  if (!after) return "Not chosen yet";
  const until = before ? `until ${formatDay(before)} (not included)` : "until now, and new mail";
  return `Mail from ${formatDay(after)} ${until}`;
}

/** Today as an ISO day in the viewer's time zone (the latest start a period can have). */
export function todayIsoDay(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

/** The board's word for a stage ("interview" -> "Interview"); the value itself if unknown. */
export function stageLabel(status: string | null | undefined): string {
  if (!status) return "";
  return isBoardStage(status) ? boardStageStyles[status].label : plainText(status, 40);
}

/**
 * Text from an email (or from a card made from one) for places that only take a string: an
 * accessible name, an option of a select. Invisible control characters are removed.
 */
export function plainText(text: string | null | undefined, maxChars = 200): string {
  return sanitizeUntrustedText(text, { maxChars }).replace(/\s+/g, " ").trim();
}

/** "Role — Employer", leaving out what is missing. */
export function cardName(title: string | null | undefined, company: string | null | undefined) {
  const parts = [plainText(title), plainText(company)].filter(Boolean);
  return parts.join(" — ");
}

/** Where a card lives in the app. The board is the page that shows every card. */
export function cardHref(jobId: number): string {
  return `/board?job=${jobId}`;
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** What one sync or import did, in words. Falls back to the server's own sentence. */
export function syncSummary(result: {
  ok: boolean;
  message: string;
  cards_created: number;
  cards_moved: number;
  review_added: number;
  alerts_imported: number;
}): string {
  if (!result.ok) return result.message;
  const parts: string[] = [];
  if (result.cards_created) parts.push(`${count(result.cards_created, "card", "cards")} created`);
  if (result.cards_moved) parts.push(`${count(result.cards_moved, "card", "cards")} moved`);
  if (result.review_added) {
    parts.push(`${count(result.review_added, "message needs", "messages need")} your review`);
  }
  if (result.alerts_imported) {
    parts.push(`${count(result.alerts_imported, "job alert", "job alerts")} sent to discovery`);
  }
  if (parts.length === 0) return result.message || "No new application mail.";
  return parts.join(", ");
}
