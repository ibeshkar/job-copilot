// What: what the search palette lists and in which order: the quick actions (Add job, Upload
//       CV, Sync Gmail, New chat, Find jobs), the server's result groups, and the icon of each
//       result type.
// Why: kept apart from the component so the order, the filtering of actions and the
//      keyboard index of every entry are plain functions with tests.
// Used by: src/features/search/GlobalSearch.tsx.

import {
  IconBookmark,
  IconFileText,
  IconMessage,
  IconMessagePlus,
  IconPlus,
  IconRefresh,
  IconSearch,
  IconUpload,
  type TablerIcon,
} from "@tabler/icons-react";

import { sanitizeUntrustedText } from "@/lib/untrusted";

import { MIN_QUERY, type SearchGroup, type SearchResult, type SearchResultType } from "./api";

export interface QuickAction {
  id: string;
  label: string;
  description: string;
  href: string;
  icon: TablerIcon;
  /** Other words that find it ("new card" finds Add job). */
  keywords: readonly string[];
}

/**
 * Each opens a page; "Add job" opens its dialog on the board and "Sync Gmail" starts a sync on
 * the Inbox when a mailbox is imported (both read once from the address, then dropped).
 */
export const QUICK_ACTIONS: readonly QuickAction[] = [
  {
    id: "add-job",
    label: "Add job",
    description: "Put a role on Applications",
    href: "/board?add=1",
    icon: IconPlus,
    keywords: ["new job", "new card", "application", "board"],
  },
  {
    id: "upload-cv",
    label: "Upload CV",
    description: "Check a CV in CV Studio",
    href: "/cv",
    icon: IconUpload,
    keywords: ["resume", "cv studio", "ats"],
  },
  {
    id: "sync-gmail",
    label: "Sync Gmail",
    description: "Look for new application emails",
    href: "/gmail?sync=1",
    icon: IconRefresh,
    keywords: ["inbox", "mail", "email"],
  },
  {
    id: "new-chat",
    label: "New chat",
    description: "Ask Copilot Chat",
    href: "/chat",
    icon: IconMessagePlus,
    keywords: ["copilot", "ask", "question"],
  },
  {
    id: "find-jobs",
    label: "Find jobs",
    description: "Search job sources",
    href: "/jobs",
    icon: IconSearch,
    keywords: ["search", "listings", "roles", "discover"],
  },
];

export const RESULT_ICONS: Record<SearchResultType, TablerIcon | null> = {
  job: null, // the company's logo
  listing: null,
  company: null,
  chat: IconMessage,
  saved_search: IconBookmark,
  cv_document: IconFileText,
};

/** Lower case without accents, as the server compares: "Köln" → "koln". */
export function fold(text: string): string {
  return text
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLocaleLowerCase("en")
    .replace(/\s+/g, " ")
    .trim();
}

/** The actions whose name or keywords contain the query; all of them for an empty query. */
export function matchingActions(query: string): QuickAction[] {
  const q = fold(query);
  if (!q) return [...QUICK_ACTIONS];
  return QUICK_ACTIONS.filter((action) =>
    [action.label, action.description, ...action.keywords].some((text) => fold(text).includes(q)),
  );
}

/** True when the query is long enough to ask the server. */
export function searchable(query: string): boolean {
  return query.trim().length >= MIN_QUERY;
}

export type PaletteEntry =
  | { kind: "action"; index: number; action: QuickAction }
  | { kind: "result"; index: number; result: SearchResult };

export interface PaletteSection {
  key: string;
  label: string;
  entries: PaletteEntry[];
}

/**
 * The sections in screen order with a running index (the keyboard order). With a query the
 * user's data comes first and the matching actions last; without one, only the actions.
 */
export function paletteSections(query: string, groups: readonly SearchGroup[]): PaletteSection[] {
  const sections: PaletteSection[] = [];
  let index = 0;
  const results = searchable(query) ? groups : [];
  for (const group of results) {
    sections.push({
      key: group.type,
      label: group.label,
      entries: group.results.map((result) => ({ kind: "result", index: index++, result })),
    });
  }
  const actions = matchingActions(query);
  if (actions.length) {
    sections.push({
      key: "actions",
      label: "Actions",
      entries: actions.map((action) => ({ kind: "action", index: index++, action })),
    });
  }
  return sections;
}

export function entryCount(sections: readonly PaletteSection[]): number {
  return sections.reduce((total, section) => total + section.entries.length, 0);
}

/** A result's text, cleaned of control and direction characters (it comes from the user's
 *  data or a posting). */
export function resultText(result: SearchResult): { label: string; secondary: string } {
  return {
    label: sanitizeUntrustedText(result.label, { maxChars: 120 }) || "Untitled",
    secondary: sanitizeUntrustedText(result.secondary, { maxChars: 120 }),
  };
}

/** Only a path on this site is opened, whatever the server sent. */
export function safeHref(href: string): string {
  return href.startsWith("/") && !href.startsWith("//") && !href.includes("\\")
    ? href
    : "/overview";
}
