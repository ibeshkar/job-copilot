// What: shows where a check comes from: the rubric entry, the vendor statements it relies
//       on, a link to each page and the date the page was read.
// Why: advice about applicant tracking systems is mostly folklore. Every finding points to
//      a published vendor statement the user can open and check — or says plainly that no
//      vendor source backs it.

import { ExternalLink } from "@/components";

import classes from "./ats.module.css";
import { formatDate } from "./model";
import type { AtsRubric, AtsRubricCheck } from "./types";

export interface RubricEntryProps {
  check: AtsRubricCheck;
}

/** One check: what it measures and the statements behind it. */
export function RubricEntry({ check }: RubricEntryProps) {
  const sources = check.sources ?? [];
  return (
    <div className={classes.detailsBody} data-testid={`rubric-entry-${check.id}`}>
      <dl className={classes.facts}>
        <dt>Rubric check</dt>
        <dd>{check.title}</dd>
        <dt>What is measured</dt>
        <dd>{check.measures}</dd>
        {check.note ? (
          <>
            <dt>Limits</dt>
            <dd>{check.note}</dd>
          </>
        ) : null}
      </dl>
      {sources.length > 0 ? (
        <ul className={classes.sourceList} aria-label={`Sources for ${check.title}`}>
          {sources.map((source) => (
            <li key={`${source.source_id}-${source.statement}`}>
              <ExternalLink href={source.url}>
                {source.vendor}: {source.title}
              </ExternalLink>
              <span className={classes.sourceMeta}>
                Page read on <time dateTime={source.accessed}>{formatDate(source.accessed)}</time>.
                Paraphrased, not a quotation:
              </span>
              {source.statement}
            </li>
          ))}
        </ul>
      ) : (
        <p className={classes.note}>
          No vendor page backs this check. It compares two documents you supplied.
        </p>
      )}
    </div>
  );
}

export interface RubricSourcesProps {
  rubric: AtsRubric;
}

/** Every vendor page behind the rubric, with the date it was read. */
export function RubricSources({ rubric }: RubricSourcesProps) {
  return (
    <ul className={classes.sourceList} aria-label="Vendor pages behind the checks">
      {rubric.sources.map((source) => (
        <li key={source.id}>
          <ExternalLink href={source.url}>
            {source.vendor}: {source.title}
          </ExternalLink>
          <span className={classes.sourceMeta}>
            Page read on <time dateTime={source.accessed}>{formatDate(source.accessed)}</time>
            {source.page_updated ? (
              <>
                {" "}
                · the page says it was last updated{" "}
                <time dateTime={source.page_updated}>{formatDate(source.page_updated)}</time>
              </>
            ) : (
              " · the page shows no date of its own"
            )}
          </span>
          {source.note}
        </li>
      ))}
    </ul>
  );
}
