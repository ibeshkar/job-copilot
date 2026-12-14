// What: the right half of CV Studio's ATS review: "ATS readability", a count of checks passed
//       and issues found, one expandable IssueCard per issue (what was extracted, the
//       suggested fix, Apply fix / Dismiss), the checks that passed, and the way to the
//       extracted text. Measurements, the rubric's sources and the disclaimer follow.
// Why: the user should see at a glance what a parser loses, open one issue at a time, and
//      decide its edit in place. Every number is a count of checks or findings: there is no
//      score, no percentage and no prediction. Each issue keeps its rubric entry and sources.

"use client";

import { Button, Title, VisuallyHidden } from "@mantine/core";
import {
  IconArrowUpRight,
  IconCheck,
  IconChevronRight,
  IconChevronUp,
  IconListSearch,
} from "@tabler/icons-react";
import { useId } from "react";

import { ErrorAlert, Icon, UntrustedText } from "@/components";
import { formatBytes } from "@/lib/files";

import { useDecideSuggestion } from "./api";
import ats from "./ats.module.css";
import classes from "./studio.module.css";
import { Disclaimer } from "./Disclaimer";
import {
  CONFIDENCE_LABEL,
  FILE_TYPE_LABEL,
  FIX_KIND_LABEL,
  SEVERITY,
  describeLocation,
  findingLineRange,
  firstSentence,
  formatDate,
  groupFindings,
  measuredEntries,
  measurementRows,
  pendingSuggestions,
  plural,
  readability,
  rubricCheckFor,
  suggestionsFor,
  type LineRange,
} from "./model";
import { RubricEntry, RubricSources } from "./Rubric";
import { ToneBadge } from "./ToneBadge";
import type { AtsRubric, CvFinding, CvMeasurements, CvReview, CvSuggestion } from "./types";

// ---------------------------------------------------------------- details of one finding

export interface FindingDetailsProps {
  finding: CvFinding;
  rubric: AtsRubric | undefined;
  /** Called with the finding's line range for "Show in the extracted text". */
  onShowLines?: (range: LineRange) => void;
}

/** Where, what was measured, how certain, the numbers and the rubric entry with its sources. */
export function FindingDetails({ finding, rubric, onShowLines }: FindingDetailsProps) {
  const location = describeLocation(finding.location);
  const range = findingLineRange(finding.location);
  const check = rubricCheckFor(rubric, finding.rubric_id);
  const numbers = measuredEntries(finding.measured);
  const severity = SEVERITY[finding.severity];

  return (
    <div className={classes.findingDetails}>
      <dl className={ats.facts}>
        <dt>Severity</dt>
        <dd>
          <ToneBadge tone={severity.tone} title={severity.description}>
            {severity.label}
          </ToneBadge>
        </dd>
        <dt>Where</dt>
        <dd>
          {location ?? "The whole file"}
          {range && onShowLines ? (
            <>
              {" "}
              <Button
                variant="subtle"
                size="compact-sm"
                leftSection={<Icon icon={IconListSearch} size={16} />}
                onClick={() => onShowLines(range)}
              >
                Show in the extracted text
                <VisuallyHidden>: {finding.title}</VisuallyHidden>
              </Button>
            </>
          ) : null}
        </dd>
        <dt>Measured</dt>
        <dd>
          <UntrustedText as="span" text={finding.evidence} />
        </dd>
        {finding.impact.trim() !== firstSentence(finding.impact) ? (
          <>
            <dt>Why it matters</dt>
            <dd>{finding.impact}</dd>
          </>
        ) : null}
        <dt>Certainty</dt>
        <dd>
          {CONFIDENCE_LABEL[finding.confidence]}
          {finding.uncertainty ? <>. {finding.uncertainty}</> : null}
        </dd>
      </dl>
      {numbers.length > 0 ? (
        <div className={ats.tableWrap}>
          <table className={ats.table}>
            <caption>The numbers behind this issue</caption>
            <thead>
              <tr>
                <th scope="col">Measurement</th>
                <th scope="col" className={ats.number}>
                  Value
                </th>
              </tr>
            </thead>
            <tbody>
              {numbers.map((entry) => (
                <tr key={entry.key}>
                  <th scope="row">{entry.label}</th>
                  <td className={ats.number}>{entry.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {check ? (
        <RubricEntry check={check} />
      ) : (
        <p className={ats.note}>
          This issue names the check “{finding.rubric_id}”, which is not in the rubric the server
          sent.
        </p>
      )}
    </div>
  );
}

export interface MeasurementsTableProps {
  measurements: CvMeasurements;
}

export function MeasurementsTable({ measurements }: MeasurementsTableProps) {
  const rows = measurementRows(measurements);
  return (
    <div className={ats.tableWrap}>
      <table className={ats.table} data-testid="ats-measurements">
        <caption>Counts measured in the uploaded file.</caption>
        <thead>
          <tr>
            <th scope="col">Measurement</th>
            <th scope="col" className={ats.number}>
              Value
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              <td className={ats.number}>{row.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- one issue

interface IssueActionsProps {
  finding: CvFinding;
  suggestions: readonly CvSuggestion[];
  documentId: number;
  onOpenVersions: () => void;
}

/** Apply fix / Dismiss: the existing accept / reject of the one edit proposed for an issue. */
function IssueActions({ finding, suggestions, documentId, onOpenVersions }: IssueActionsProps) {
  const decide = useDecideSuggestion(documentId);
  const own = suggestionsFor(finding, suggestions);
  const pending = pendingSuggestions(own);
  const decision = decide.data;

  if (decision && !decide.isPending) {
    const accepted = decision.suggestion.status === "accepted";
    return (
      <p className={classes.issueOutcome} role="status" data-testid="cv-issue-outcome">
        {accepted
          ? decision.revision_created
            ? `Fix applied: revision ${decision.revision.number} was made. Your original file is kept.`
            : "Fix applied."
          : "Dismissed. The CV stays as it is."}{" "}
        <Button variant="subtle" size="compact-sm" onClick={onOpenVersions}>
          See versions
        </Button>
      </p>
    );
  }

  if (pending.length === 1) {
    const suggestion = pending[0]!;
    return (
      <>
        <div className={classes.issueButtons}>
          <Button
            onClick={() => decide.mutate({ suggestionId: suggestion.id, accept: true })}
            loading={decide.isPending && decide.variables?.accept === true}
            disabled={decide.isPending}
            aria-label={`Apply fix: ${suggestion.title}`}
          >
            Apply fix
          </Button>
          <Button
            variant="default"
            onClick={() => decide.mutate({ suggestionId: suggestion.id, accept: false })}
            loading={decide.isPending && decide.variables?.accept === false}
            disabled={decide.isPending}
            aria-label={`Dismiss: ${suggestion.title}`}
          >
            Dismiss
          </Button>
        </div>
        <p className={classes.issueHint}>
          Apply fix saves the change as a new revision and keeps your original file.
        </p>
        <ErrorAlert error={decide.error} title="The decision was not saved" />
      </>
    );
  }
  if (pending.length > 1) {
    return (
      <div className={classes.issueButtons}>
        <p className={classes.issueHint}>
          {plural(pending.length, "edit")} are proposed for this issue. Each is decided on its own.
        </p>
        <Button variant="default" onClick={onOpenVersions}>
          Review the edits
        </Button>
      </div>
    );
  }
  if (own.length > 0) {
    const accepted = own.some((suggestion) => suggestion.status === "accepted");
    return (
      <p className={classes.issueOutcome}>
        {accepted ? "Fix applied in a new revision." : "Dismissed."}{" "}
        <Button variant="subtle" size="compact-sm" onClick={onOpenVersions}>
          See versions
        </Button>
      </p>
    );
  }
  if (finding.fix_kind === "export") {
    return (
      <p className={classes.issueHint}>
        The single-column export fixes this. Approve a revision and export it under Versions.
      </p>
    );
  }
  if (finding.fix_kind === "manual") {
    return <p className={classes.issueHint}>This needs a new file from you: use Upload CV.</p>;
  }
  return null;
}

export interface IssueCardProps {
  finding: CvFinding;
  rubric: AtsRubric | undefined;
  suggestions: readonly CvSuggestion[];
  documentId: number;
  expanded: boolean;
  onToggle: () => void;
  onShowLines: (range: LineRange) => void;
  onOpenVersions: () => void;
}

export function IssueCard({
  finding,
  rubric,
  suggestions,
  documentId,
  expanded,
  onToggle,
  onShowLines,
  onOpenVersions,
}: IssueCardProps) {
  const bodyId = useId();
  const severity = SEVERITY[finding.severity];
  return (
    <article
      className={classes.issue}
      data-expanded={expanded || undefined}
      data-finding={finding.key}
      aria-label={finding.title}
    >
      <h3 className={classes.issueHeading}>
        <button
          type="button"
          className={classes.issueToggle}
          aria-expanded={expanded}
          aria-controls={bodyId}
          onClick={onToggle}
        >
          <span className={classes.dot} data-tone={severity.tone} aria-hidden="true" />
          <span className={classes.issueTitle}>
            <UntrustedText as="span" text={finding.title} preserveLineBreaks={false} />
            <VisuallyHidden>. {severity.label}.</VisuallyHidden>
          </span>
          <Icon icon={expanded ? IconChevronUp : IconChevronRight} size={20} />
        </button>
      </h3>
      <div id={bodyId} className={classes.issueBody} hidden={!expanded}>
        {expanded ? (
          <>
            <p className={classes.issueImpact}>{firstSentence(finding.impact)}</p>
            {finding.excerpt ? (
              <div className={classes.extracted}>
                <p className={classes.boxLabel}>Extracted</p>
                <UntrustedText as="p" text={finding.excerpt} className={classes.boxText} />
              </div>
            ) : (
              <div className={classes.extracted}>
                <p className={classes.boxLabel}>Measured</p>
                <UntrustedText as="p" text={finding.evidence} className={classes.boxText} />
              </div>
            )}
            <div className={classes.suggested}>
              <p className={classes.boxLabel}>
                Suggested fix
                {/* An edit is applied with the buttons below; other kinds say who fixes it. */}
                {finding.fix_kind === "suggestion" ? null : (
                  <span className={classes.boxLabelNote}>
                    {" "}
                    · {FIX_KIND_LABEL[finding.fix_kind]}
                  </span>
                )}
              </p>
              <UntrustedText as="p" text={finding.fix} className={classes.boxText} />
            </div>
            <IssueActions
              finding={finding}
              suggestions={suggestions}
              documentId={documentId}
              onOpenVersions={onOpenVersions}
            />
            <details className={ats.details}>
              <summary>
                Details and sources
                <VisuallyHidden> for: {finding.title}</VisuallyHidden>
              </summary>
              <div className={ats.detailsBody}>
                <FindingDetails finding={finding} rubric={rubric} onShowLines={onShowLines} />
              </div>
            </details>
          </>
        ) : null}
      </div>
    </article>
  );
}

// ---------------------------------------------------------------- the panel

export interface ReadabilityPanelProps {
  review: CvReview;
  /** The open issue (its key), or null when every issue is closed. */
  selectedKey: string | null;
  onSelect: (key: string | null) => void;
  onShowLines: (range: LineRange) => void;
  onOpenExtracted: () => void;
  onOpenVersions: () => void;
  onOpenTailor: () => void;
}

export function ReadabilityPanel({
  review,
  selectedKey,
  onSelect,
  onShowLines,
  onOpenExtracted,
  onOpenVersions,
  onOpenTailor,
}: ReadabilityPanelProps) {
  const { issues, passed } = readability(review.rubric, review.findings);
  const tailoring = groupFindings(review.findings).tailoring;
  const issueKeys = new Set(issues.map((finding) => finding.key));
  const otherPending = pendingSuggestions(review.suggestions).filter(
    (suggestion) => !suggestion.finding_key || !issueKeys.has(suggestion.finding_key),
  ).length;
  const document = review.document;

  return (
    <section className={classes.review} aria-labelledby="ats-readability-title">
      <Title order={2} className={classes.reviewTitle} id="ats-readability-title">
        ATS readability
      </Title>
      <p className={classes.summary} data-testid="ats-summary">
        <span className={classes.summaryPart}>
          <span className={classes.passIcon} aria-hidden="true">
            <Icon icon={IconCheck} size={16} />
          </span>
          {plural(passed.length, "check")} passed
        </span>
        <span className={classes.summaryDivider} aria-hidden="true" />
        <span className={classes.summaryPart}>
          <span className={classes.dot} data-tone={issues.length ? "amber" : "green"} />
          {issues.length === 0 ? "no issues" : plural(issues.length, "issue")}
        </span>
      </p>

      {issues.length === 0 ? (
        <p className={ats.note} data-testid="ats-no-parseability-findings">
          No parseability problem was measured in this file. That is a statement about these checks,
          not a guarantee about any particular system.
        </p>
      ) : (
        <ul className={classes.issues} aria-label="Issues">
          {issues.map((finding) => (
            <li key={finding.key}>
              <IssueCard
                finding={finding}
                rubric={review.rubric}
                suggestions={review.suggestions}
                documentId={document.id}
                expanded={finding.key === selectedKey}
                onToggle={() => onSelect(finding.key === selectedKey ? null : finding.key)}
                onShowLines={onShowLines}
                onOpenVersions={onOpenVersions}
              />
            </li>
          ))}
        </ul>
      )}

      {passed.length > 0 ? (
        <ul className={classes.passed} aria-label="Checks passed">
          {passed.map((check) => (
            <li key={check.id} className={classes.passedItem}>
              <span className={classes.passIcon} aria-hidden="true">
                <Icon icon={IconCheck} size={16} />
              </span>
              {check.title}
              <VisuallyHidden>: passed</VisuallyHidden>
            </li>
          ))}
        </ul>
      ) : null}

      <div className={classes.reviewLinks}>
        <Button
          variant="subtle"
          className={classes.textLink}
          rightSection={<Icon icon={IconArrowUpRight} size={16} />}
          onClick={onOpenExtracted}
        >
          View extracted text
        </Button>
      </div>

      {otherPending > 0 || tailoring.length > 0 ? (
        <p className={ats.note}>
          {otherPending > 0
            ? `${plural(otherPending, "other edit")} ${otherPending === 1 ? "waits" : "wait"} for your decision under Versions. `
            : ""}
          {tailoring.length > 0
            ? `${plural(tailoring.length, "note")} about one job ${tailoring.length === 1 ? "is" : "are"} under Tailor to job.`
            : ""}{" "}
          {otherPending > 0 ? (
            <Button variant="subtle" size="compact-sm" onClick={onOpenVersions}>
              Open Versions
            </Button>
          ) : (
            <Button variant="subtle" size="compact-sm" onClick={onOpenTailor}>
              Open Tailor to job
            </Button>
          )}
        </p>
      ) : null}

      <Disclaimer text={review.disclaimer} />

      <details className={ats.details}>
        <summary>All measurements of this file</summary>
        <div className={ats.detailsBody}>
          <MeasurementsTable measurements={review.measurements} />
        </div>
      </details>
      <details className={ats.details}>
        <summary>The vendor pages behind the checks</summary>
        <div className={ats.detailsBody}>
          <RubricSources rubric={review.rubric} />
        </div>
      </details>
      <p className={classes.fileFacts}>
        {FILE_TYPE_LABEL[document.file_type]}, {formatBytes(document.size_bytes)}
        {typeof document.page_count === "number"
          ? `, ${plural(document.page_count, "page")}`
          : ""}{" "}
        · reviewed {formatDate(document.created_at)}
      </p>
    </section>
  );
}
