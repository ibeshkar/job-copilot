// What: the "Findings" view: a summary of what was measured, then every finding with its
//       location, the measurement, impact, proposed fix, severity, certainty and the rubric
//       entry (with sources) it comes from. Parseability and optional tailoring are two
//       separately labelled groups. Below: the measurements table and the rubric's sources.
// Why: the user should see at a glance what is wrong and open the details on demand. The
//      view shows counts of findings and measured numbers only — no score, no percentage.

"use client";

import { Button, Title, VisuallyHidden } from "@mantine/core";
import { IconListSearch } from "@tabler/icons-react";
import { useId } from "react";

import { UntrustedText } from "@/components";

import classes from "./ats.module.css";
import { Disclaimer } from "./Disclaimer";
import {
  CONFIDENCE_LABEL,
  FIX_KIND_LABEL,
  SEVERITY,
  countBySeverity,
  describeLocation,
  findingLineRange,
  groupFindings,
  measuredEntries,
  measurementRows,
  plural,
  rubricCheckFor,
  type LineRange,
} from "./model";
import { RubricEntry, RubricSources } from "./Rubric";
import { ToneBadge } from "./ToneBadge";
import type { AtsRubric, CvFinding, CvMeasurements, CvReview } from "./types";

export interface FindingCardProps {
  finding: CvFinding;
  rubric: AtsRubric | undefined;
  /** Called with the finding's line range for "Show in the extracted text". */
  onShowLines?: (range: LineRange) => void;
}

export function FindingCard({ finding, rubric, onShowLines }: FindingCardProps) {
  const titleId = useId();
  const severity = SEVERITY[finding.severity];
  const location = describeLocation(finding.location);
  const range = findingLineRange(finding.location);
  const check = rubricCheckFor(rubric, finding.rubric_id);
  const numbers = measuredEntries(finding.measured);

  return (
    <article className={classes.card} aria-labelledby={titleId} data-finding={finding.key}>
      <div className={classes.cardHeader}>
        <Title order={3} size="h4" id={titleId} className={classes.cardTitle}>
          <UntrustedText as="span" text={finding.title} preserveLineBreaks={false} />
        </Title>
        <div className={classes.badges}>
          <ToneBadge tone={severity.tone} title={severity.description}>
            {severity.label}
          </ToneBadge>
        </div>
      </div>

      <dl className={classes.facts}>
        <dt>Where</dt>
        <dd>
          {location ?? "The whole file"}
          {range && onShowLines ? (
            <>
              {" "}
              <Button
                variant="subtle"
                size="compact-sm"
                leftSection={<IconListSearch size={14} aria-hidden="true" />}
                onClick={() => onShowLines(range)}
              >
                Show in the extracted text
                <VisuallyHidden>: {finding.title}</VisuallyHidden>
              </Button>
            </>
          ) : null}
        </dd>
        {finding.excerpt ? (
          <>
            <dt>Excerpt</dt>
            <dd>
              <UntrustedText as="blockquote" text={finding.excerpt} className={classes.excerpt} />
            </dd>
          </>
        ) : null}
        <dt>Measured</dt>
        <dd>
          <UntrustedText as="span" text={finding.evidence} />
        </dd>
        <dt>Impact</dt>
        <dd>{finding.impact}</dd>
        <dt>Proposed fix</dt>
        <dd>
          <UntrustedText as="span" text={finding.fix} />{" "}
          <span className={classes.muted}>({FIX_KIND_LABEL[finding.fix_kind]}.)</span>
        </dd>
        <dt>Certainty</dt>
        <dd>
          {CONFIDENCE_LABEL[finding.confidence]}
          {finding.uncertainty ? <>. {finding.uncertainty}</> : null}
        </dd>
      </dl>

      <details className={classes.details}>
        <summary>
          Numbers and sources
          <VisuallyHidden> for: {finding.title}</VisuallyHidden>
        </summary>
        <div className={classes.detailsBody}>
          {numbers.length > 0 ? (
            <div className={classes.tableWrap}>
              <table className={classes.table}>
                <caption>The numbers behind this finding</caption>
                <thead>
                  <tr>
                    <th scope="col">Measurement</th>
                    <th scope="col" className={classes.number}>
                      Value
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {numbers.map((entry) => (
                    <tr key={entry.key}>
                      <th scope="row">{entry.label}</th>
                      <td className={classes.number}>{entry.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {check ? (
            <RubricEntry check={check} />
          ) : (
            <p className={classes.note}>
              This finding names the check “{finding.rubric_id}”, which is not in the rubric the
              server sent.
            </p>
          )}
        </div>
      </details>
    </article>
  );
}

export interface MeasurementsTableProps {
  measurements: CvMeasurements;
}

export function MeasurementsTable({ measurements }: MeasurementsTableProps) {
  const rows = measurementRows(measurements);
  return (
    <div className={classes.tableWrap}>
      <table className={classes.table} data-testid="ats-measurements">
        <caption>Counts measured in the uploaded file.</caption>
        <thead>
          <tr>
            <th scope="col">Measurement</th>
            <th scope="col" className={classes.number}>
              Value
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              <td className={classes.number}>{row.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export interface FindingsPanelProps {
  review: CvReview;
  /** Edits that still wait for a decision. */
  pendingEdits: number;
  onShowLines: (range: LineRange) => void;
  onOpenEdits: () => void;
  onOpenTailoring: () => void;
  onOpenExport: () => void;
}

export function FindingsPanel({
  review,
  pendingEdits,
  onShowLines,
  onOpenEdits,
  onOpenTailoring,
  onOpenExport,
}: FindingsPanelProps) {
  const groups = groupFindings(review.findings);
  const counts = countBySeverity(groups.parseability);
  const tailoringEdits = review.suggestions.filter(
    (suggestion) => suggestion.category === "tailoring",
  ).length;

  return (
    <div className={classes.stack}>
      <section className={classes.section} aria-labelledby="ats-summary-title">
        <Title order={2} size="h3" id="ats-summary-title" className={classes.sectionTitle}>
          What was found
        </Title>
        <ul className={classes.summary} data-testid="ats-summary">
          <li className={classes.summaryItem}>
            <span className={classes.summaryValue}>{counts.blocks_parsing}</span>
            <span className={classes.summaryLabel}>
              {counts.blocks_parsing === 1 ? "finding blocks" : "findings block"} parsing
            </span>
          </li>
          <li className={classes.summaryItem}>
            <span className={classes.summaryValue}>{counts.may_lose_information}</span>
            <span className={classes.summaryLabel}>
              {counts.may_lose_information === 1 ? "finding" : "findings"} may lose information
            </span>
          </li>
          <li className={classes.summaryItem}>
            <span className={classes.summaryValue}>{counts.cosmetic}</span>
            <span className={classes.summaryLabel}>
              cosmetic {counts.cosmetic === 1 ? "finding" : "findings"}
            </span>
          </li>
          <li className={classes.summaryItem}>
            <span className={classes.summaryValue}>{pendingEdits}</span>
            <span className={classes.summaryLabel}>
              proposed {pendingEdits === 1 ? "edit waits" : "edits wait"} for your decision
            </span>
          </li>
        </ul>
        <div className={classes.actions}>
          {pendingEdits > 0 ? (
            <Button onClick={onOpenEdits}>Review {plural(pendingEdits, "proposed edit")}</Button>
          ) : (
            <Button onClick={onOpenExport}>Continue to approve and export</Button>
          )}
        </div>
        <Disclaimer text={review.disclaimer} />
      </section>

      <section className={classes.section} aria-labelledby="ats-parseability-title">
        <Title order={2} size="h3" id="ats-parseability-title" className={classes.sectionTitle}>
          Parseability: can a parser read this file?
        </Title>
        <p className={classes.lead}>
          Measured in your file, ordered by how much a parser is likely to lose. Each finding names
          the place, what was counted, and how to fix it.
        </p>
        {groups.parseability.length === 0 ? (
          <p className={classes.note} data-testid="ats-no-parseability-findings">
            No parseability problem was measured in this file. That is a statement about these
            checks, not a guarantee about any particular system.
          </p>
        ) : (
          <ul className={classes.plainList} aria-label="Parseability findings">
            {groups.parseability.map((finding) => (
              <li key={finding.key}>
                <FindingCard finding={finding} rubric={review.rubric} onShowLines={onShowLines} />
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={classes.section} aria-labelledby="ats-tailoring-title">
        <Title order={2} size="h3" id="ats-tailoring-title" className={classes.sectionTitle}>
          Optional: tailoring to a specific job
        </Title>
        <p className={classes.lead}>
          Separate from parseability. A file can be perfectly readable and still not mention a skill
          one posting asks for. Tailoring compares your CV with one job from your board and asks you
          about each missing skill — nothing is added unless you confirm it and accept the edit.
        </p>
        {groups.tailoring.length > 0 ? (
          <ul className={classes.plainList} aria-label="Tailoring findings">
            {groups.tailoring.map((finding) => (
              <li key={finding.key}>
                <FindingCard finding={finding} rubric={review.rubric} onShowLines={onShowLines} />
              </li>
            ))}
          </ul>
        ) : null}
        <p className={classes.note}>
          {tailoringEdits > 0
            ? `${plural(tailoringEdits, "tailoring edit")} from your answers or your own wording ${
                tailoringEdits === 1 ? "is" : "are"
              } listed under Edits.`
            : "You have not tailored this CV to a job."}
        </p>
        <div className={classes.actions}>
          <Button variant="default" onClick={onOpenTailoring}>
            Tailor to a job
          </Button>
        </div>
      </section>

      <section className={classes.section} aria-labelledby="ats-measurements-title">
        <Title order={2} size="h3" id="ats-measurements-title" className={classes.sectionTitle}>
          Measurements and sources
        </Title>
        <details className={classes.details}>
          <summary>All measurements of this file</summary>
          <div className={classes.detailsBody}>
            <MeasurementsTable measurements={review.measurements} />
          </div>
        </details>
        <details className={classes.details}>
          <summary>The vendor pages behind the checks</summary>
          <div className={classes.detailsBody}>
            <RubricSources rubric={review.rubric} />
          </div>
        </details>
      </section>
    </div>
  );
}
