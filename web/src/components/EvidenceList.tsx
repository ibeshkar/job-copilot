// What: the quoted passages that back a statement, each with the document it came from.
// Why: every recommendation must be traceable to the user's own material. The quote and the
//      document name are text from uploads, so they are rendered through <UntrustedText>.

import { VisuallyHidden } from "@mantine/core";

import classes from "./EvidenceList.module.css";
import { UntrustedText } from "./UntrustedText";

export interface EvidenceItem {
  /** The source id (chunk id) — shown so a quote can be traced. */
  id: string;
  /** The document the quote is from, e.g. "cv_2026.pdf". */
  source: string;
  /** The quoted text. */
  snippet: string;
  /** 0 to 1; shown as a percentage when given. */
  relevance?: number | null;
}

export interface EvidenceListProps {
  items: readonly EvidenceItem[];
  /** Accessible name of the list. Default "Evidence". */
  label?: string;
  /** Shown instead of the list when there are no items. */
  emptyText?: string;
  /** Cut each quote after this many lines. */
  lineClamp?: number;
}

export function EvidenceList({
  items,
  label = "Evidence",
  emptyText = "No supporting passage was found in your documents.",
  lineClamp,
}: EvidenceListProps) {
  if (items.length === 0) {
    return <p className={classes.empty}>{emptyText}</p>;
  }
  return (
    <ul className={classes.list} aria-label={label}>
      {items.map((item) => (
        <li key={item.id}>
          <figure className={classes.item}>
            <UntrustedText
              as="blockquote"
              text={item.snippet}
              className={classes.quote}
              lineClamp={lineClamp}
            />
            <figcaption className={classes.source}>
              <VisuallyHidden>Source: </VisuallyHidden>
              <UntrustedText
                as="span"
                text={item.source}
                className={classes.doc}
                preserveLineBreaks={false}
              />
              <span className={classes.id}>
                <VisuallyHidden>, passage </VisuallyHidden>
                {item.id}
              </span>
              {typeof item.relevance === "number" ? (
                <span>{Math.round(Math.min(Math.max(item.relevance, 0), 1) * 100)}% match</span>
              ) : null}
            </figcaption>
          </figure>
        </li>
      ))}
    </ul>
  );
}
