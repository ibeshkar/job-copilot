// What: groups the rows of an import preview by what the import would do with each message.
// Why: the user decides about the import as a whole, so the preview answers four questions
//      in a fixed order: which cards would be created, which messages would be linked to a
//      card, which need a decision, and which are left out.
// Used by: PreviewResults.tsx.

import type { GmailPreview, GmailPreviewRow } from "./types";

export type PreviewGroupKey = "create" | "link" | "review" | "left_out";

export interface PreviewGroup {
  key: PreviewGroupKey;
  title: string;
  description: string;
  rows: GmailPreviewRow[];
}

export interface GroupOptions {
  /** The "create cards for past applications" choice. Default true. */
  createCards?: boolean;
}

const GROUP_ORDER: PreviewGroupKey[] = ["create", "link", "review", "left_out"];

/**
 * Which group a row belongs to. With card creation off, the backend does not create a card
 * for a past application; that message, and messages that would have been linked to the new
 * card, wait in the review queue instead (app/gmail/match.py, `plan`).
 */
export function previewGroupOf(row: GmailPreviewRow, createCards = true): PreviewGroupKey {
  switch (row.proposed_action) {
    case "create_card":
      return createCards ? "create" : "review";
    case "move_card":
      return !createCards && (row.job_id === null || row.job_id === undefined) ? "review" : "link";
    case "review":
      return "review";
    case "discovery":
    case "ignore":
      return "left_out";
  }
}

function describe(
  key: PreviewGroupKey,
  createCards: boolean,
): { title: string; description: string } {
  switch (key) {
    case "create":
      return {
        title: "New cards",
        description:
          "Past applications that have no card yet. The import creates one card for each, in Applied.",
      };
    case "link":
      return {
        title: "Linked to a card",
        description:
          "Messages that clearly belong to a card. The import links them and moves the card when the message confirms a later stage.",
      };
    case "review":
      return {
        title: "Needs your review",
        description: createCards
          ? "Messages that could belong to more than one card, or whose wording is unclear. They wait in the review queue; nothing is changed until you decide."
          : "Card creation is switched off, so past applications without a card wait in the review queue together with the uncertain messages. Nothing is changed until you decide.",
      };
    case "left_out":
      return {
        title: "Not imported",
        description:
          "Job alerts belong to job discovery, and a recruiter's interest alone is not an application. No card is created or moved for these.",
      };
  }
}

/** All four groups in a fixed order; a group without rows has an empty `rows`. */
export function groupPreview(rows: readonly GmailPreviewRow[], options: GroupOptions = {}) {
  const createCards = options.createCards ?? true;
  const byKey = new Map<PreviewGroupKey, GmailPreviewRow[]>(GROUP_ORDER.map((key) => [key, []]));
  for (const row of rows) byKey.get(previewGroupOf(row, createCards))?.push(row);
  return GROUP_ORDER.map((key): PreviewGroup => ({
    key,
    ...describe(key, createCards),
    rows: byKey.get(key) ?? [],
  }));
}

/**
 * Messages the search found that turned out not to be application mail. They have no row:
 * nothing is kept about them.
 */
export function unrelatedCount(
  preview: Pick<GmailPreview, "scanned" | "already_imported" | "rows">,
) {
  return Math.max(0, preview.scanned - preview.already_imported - preview.rows.length);
}

/** True when the preview found nothing an import would act on. */
export function previewIsEmpty(preview: Pick<GmailPreview, "rows">): boolean {
  return preview.rows.length === 0;
}
