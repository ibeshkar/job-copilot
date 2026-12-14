// What: the words, link and icon of each notification, and the bell's accessible name.
// Why: plain functions with tests; the same wording rules as Overview ("<Company>: …"), the
//      board's stage names (Rejected is shown as "Closed"), and links only to pages of this
//      site.
// Used by: src/features/notifications/NotificationBell.tsx.

import {
  IconAlertTriangle,
  IconArrowRight,
  IconBell,
  IconCalendarEvent,
  IconMail,
  IconSearch,
  type TablerIcon,
} from "@tabler/icons-react";

import { sanitizeUntrustedText } from "@/lib/untrusted";
import { boardStageStyles, isBoardStage } from "@/theme";

import { dueText, SOURCE_LABELS } from "../overview/model";
import type { NotificationItem } from "./api";

export const NOTIFICATION_ICONS: Record<NotificationItem["kind"], TablerIcon> = {
  stage_move: IconArrowRight,
  gmail_review: IconMail,
  interview_soon: IconCalendarEvent,
  run_failed: IconAlertTriangle,
  saved_search_new: IconSearch,
};

export const FALLBACK_ICON = IconBell;

/** "Notifications, 3 unread"; "Notifications" when nothing is unread. */
export function bellLabel(unread: number): string {
  if (unread > 9) return "Notifications, more than 9 unread"; // the badge shows "9+"
  return unread > 0 ? `Notifications, ${unread} unread` : "Notifications";
}

/** The number on the badge: 1 to 9, then "9+". */
export function badgeText(unread: number): string {
  return unread > 9 ? "9+" : String(unread);
}

/** The board's column name; the Rejected stage is shown as "Closed" across the app. */
function stageName(status: string | null | undefined): string {
  if (status === "rejected") return "Closed";
  return status && isBoardStage(status) ? boardStageStyles[status].label : (status ?? "");
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/**
 * The line of a notification: who it is about (shown as text, it comes from a posting or a
 * message header) and what happened, plus a short detail line.
 * Example: { lead: "Nordlicht Robotics", text: "moved to Interview", detail: "From an email" }.
 */
export function notificationLine(
  item: NotificationItem,
  now: Date,
): { lead: string | null; text: string; detail: string } {
  const company = sanitizeUntrustedText(item.job?.company || item.company || "", {
    maxChars: 80,
  });
  const lead = company || null;
  const withLead = (text: string): string => (lead ? lowerFirst(text) : text);
  switch (item.kind) {
    case "stage_move":
      return {
        lead,
        text: withLead(`Moved to ${stageName(item.to_status)}`),
        detail: SOURCE_LABELS[item.source ?? ""] ?? "",
      };
    case "gmail_review":
      return {
        lead,
        text: withLead("An email needs your decision"),
        detail: sanitizeUntrustedText(item.title, { maxChars: 80 }),
      };
    case "interview_soon":
      return {
        lead,
        text: withLead(
          `Interview ${dueText(item.due_at ?? item.at, item.timed, now).toLowerCase()}`,
        ),
        detail: sanitizeUntrustedText(item.title, { maxChars: 80 }),
      };
    case "run_failed":
      return {
        lead,
        text: withLead(`${item.title} did not finish`),
        detail: sanitizeUntrustedText(item.error_message, { maxChars: 120 }),
      };
    case "saved_search_new": {
      const name = sanitizeUntrustedText(item.title, { maxChars: 80 }) || "A saved search";
      const count = item.new_count;
      return {
        lead: name,
        text: `${count} new result${count === 1 ? "" : "s"}`,
        detail: "Saved search",
      };
    }
    default:
      return { lead, text: item.title, detail: "" };
  }
}

/** The page that settles a notification. */
export function notificationHref(item: NotificationItem): string {
  switch (item.kind) {
    case "gmail_review":
      return item.evidence_id
        ? `/gmail?tab=review&update=message-${item.evidence_id}`
        : "/gmail?tab=review";
    case "saved_search_new":
      return item.search_id ? `/jobs?search=${item.search_id}` : "/jobs";
    case "run_failed":
      if (item.job) return `/board/${item.job.id}`;
      if (item.run_kind?.startsWith("gmail")) return "/gmail";
      if (item.run_kind?.includes("documents")) return "/memory#documents";
      return "/overview";
    default:
      return item.job ? `/board/${item.job.id}` : "/board";
  }
}

/** "View all" in the bell: Overview's Recent changes. */
export const VIEW_ALL_HREF = "/overview#recent";
