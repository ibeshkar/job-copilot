// What: a word-level comparison of two texts, split into what each side shows.
// Why: <SideBySideDiff> marks removed words on the original and added words on the proposal,
//      so a reader sees exactly what an edit changes — no more, no less.

import { diffWordsWithSpace } from "diff";

export type DiffKind = "same" | "removed" | "added";

export interface DiffSegment {
  text: string;
  kind: DiffKind;
}

export interface WordDiff {
  /** The original text in order: unchanged and removed segments. */
  original: DiffSegment[];
  /** The proposed text in order: unchanged and added segments. */
  proposed: DiffSegment[];
  /** Number of removed words. */
  removedWords: number;
  /** Number of added words. */
  addedWords: number;
  /** True when both texts are the same. */
  identical: boolean;
}

function countWords(text: string): number {
  return text.split(/\s+/).filter(Boolean).length;
}

export function wordDiff(original: string, proposed: string): WordDiff {
  const result: WordDiff = {
    original: [],
    proposed: [],
    removedWords: 0,
    addedWords: 0,
    identical: original === proposed,
  };
  for (const part of diffWordsWithSpace(original, proposed)) {
    if (part.added) {
      result.proposed.push({ text: part.value, kind: "added" });
      result.addedWords += countWords(part.value);
    } else if (part.removed) {
      result.original.push({ text: part.value, kind: "removed" });
      result.removedWords += countWords(part.value);
    } else {
      result.original.push({ text: part.value, kind: "same" });
      result.proposed.push({ text: part.value, kind: "same" });
    }
  }
  return result;
}

/** A sentence for screen readers and captions, e.g. "3 words removed, 5 added". */
export function describeDiff(
  diff: Pick<WordDiff, "removedWords" | "addedWords" | "identical">,
): string {
  if (diff.identical) return "No changes";
  const words = (count: number): string => `${count} ${count === 1 ? "word" : "words"}`;
  return `${words(diff.removedWords)} removed, ${words(diff.addedWords)} added`;
}
