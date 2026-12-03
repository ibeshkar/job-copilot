// What: the "Approve & export" view: approve the current revision, export the approved one
//       as DOCX and PDF, read the verification report (per file: reading order kept,
//       approved facts found, the same measurements before and after), download the files,
//       and link the approved revision to a job on the board.
// Why: "ATS-friendly export" is a claim; the report replaces it with what was measured when
//      both files were read back. Export exists only for a revision the user approved — an
//      edit after the approval makes a new, unapproved revision, and the view says so.

"use client";

import { Button, Checkbox, NativeSelect, Title } from "@mantine/core";
import { IconDownload } from "@tabler/icons-react";
import { useState } from "react";

import { ErrorAlert, UntrustedText } from "@/components";
import { formatBytes } from "@/lib/files";

import {
  useApproveRevision,
  useBoardJobs,
  useCvExportReport,
  useDownloadExport,
  useExportRevision,
  useLinkRevisionToJob,
  useUnlinkJob,
} from "./api";
import classes from "./ats.module.css";
import {
  FILE_TYPE_LABEL,
  comparisonRows,
  exportState,
  formatDate,
  jobLabel,
  pendingSuggestions,
  plural,
  type ExportState,
} from "./model";
import { Notice } from "./Notice";
import { ToneBadge } from "./ToneBadge";
import type { CvExportFile, CvExportReport, CvReview, CvRevisionSummary, FileType } from "./types";

// ---------------------------------------------------------------- verification report

function FileCard({
  file,
  onDownload,
  downloading,
}: {
  file: CvExportFile;
  onDownload?: (file: CvExportFile) => void;
  downloading: boolean;
}) {
  const check = file.verification;
  const missing = check.missing_facts ?? [];
  const type = FILE_TYPE_LABEL[file.file_type];
  return (
    <article
      className={classes.card}
      aria-label={`${type} file`}
      data-export-file={file.file_type}
      data-passed={check.passed ? "true" : "false"}
    >
      <div className={classes.cardHeader}>
        <Title order={3} size="h4" className={classes.cardTitle}>
          {type}
        </Title>
        <ToneBadge tone={check.passed ? "green" : "red"}>
          {check.passed ? "Checks passed" : "A check failed"}
        </ToneBadge>
      </div>
      <dl className={classes.facts}>
        <dt>File</dt>
        <dd>
          <UntrustedText as="span" text={file.file_name} preserveLineBreaks={false} /> (
          {formatBytes(file.size_bytes)})
        </dd>
        <dt>Reading order</dt>
        <dd data-check="order">
          {check.order_matches ? "Preserved" : "Not preserved"}: {check.lines_in_order} of{" "}
          {check.lines_total} lines found in order
          {check.first_line_out_of_order ? (
            <>
              . First line out of order:{" "}
              <UntrustedText as="span" text={`“${check.first_line_out_of_order}”`} />
            </>
          ) : null}
        </dd>
        <dt>Approved facts</dt>
        <dd data-check="facts">
          {check.facts_found} of {check.facts_total} found
          {missing.length > 0 ? (
            <ul className={classes.chips} aria-label={`Facts missing from the ${type} file`}>
              {missing.map((fact) => (
                <li key={`${fact.kind}-${fact.value}`} className={classes.chip} data-tone="red">
                  <UntrustedText as="span" text={fact.value} preserveLineBreaks={false} />
                </li>
              ))}
            </ul>
          ) : null}
        </dd>
        <dt>Blocks parsing</dt>
        <dd data-check="blocking">
          {plural(check.blocking_after, "finding")} in this file ({check.blocking_before} in your
          upload)
        </dd>
        {check.text_status === "insufficient_text" ? (
          <>
            <dt>Text</dt>
            <dd>The exported file has no readable text.</dd>
          </>
        ) : null}
        <dt>Checksum</dt>
        <dd className={classes.hash}>SHA-256 {file.sha256}</dd>
      </dl>
      {onDownload ? (
        <div className={classes.actions}>
          <Button
            variant="default"
            leftSection={<IconDownload size={16} aria-hidden="true" />}
            onClick={() => onDownload(file)}
            loading={downloading}
            aria-label={`Download ${file.file_name}`}
          >
            Download {type}
          </Button>
        </div>
      ) : null}
    </article>
  );
}

export interface VerificationReportProps {
  report: CvExportReport;
  /** The number of the exported revision, for the heading. */
  revisionNumber: number | null;
  onDownload?: (file: CvExportFile) => void;
  /** The file type being downloaded right now. */
  downloading?: FileType | null;
}

export function VerificationReport({
  report,
  revisionNumber,
  onDownload,
  downloading = null,
}: VerificationReportProps) {
  const [showZero, setShowZero] = useState(false);
  const rows = comparisonRows(report.files, { includeZero: showZero });
  const types = report.files.map((file) => file.file_type);
  const notApplied = report.not_applied ?? [];
  const remaining = [
    ...new Set(
      report.files.flatMap((file) =>
        (file.verification.remaining_findings ?? []).map((finding) => finding.title),
      ),
    ),
  ];

  return (
    <section
      className={classes.section}
      aria-labelledby="ats-report-title"
      data-testid="ats-verification-report"
      data-passed={report.passed ? "true" : "false"}
    >
      <div className={classes.cardHeader}>
        <Title order={2} size="h3" id="ats-report-title" className={classes.sectionTitle}>
          Verification report{revisionNumber !== null ? ` for revision ${revisionNumber}` : ""}
        </Title>
        <ToneBadge tone={report.passed ? "green" : "red"}>
          {report.passed ? "Both files passed the re-read" : "A check failed"}
        </ToneBadge>
      </div>
      <p className={classes.lead}>
        Both files were opened again with the same reader that read your upload. These are the
        numbers it measured; they describe these files, not how any particular system will treat
        them.
      </p>
      <UntrustedText text={report.summary} className={classes.note} />

      <div className={classes.fileCards}>
        {report.files.map((file) => (
          <FileCard
            key={file.file_type}
            file={file}
            onDownload={onDownload}
            downloading={downloading === file.file_type}
          />
        ))}
      </div>

      <div className={classes.tableWrap}>
        <table className={classes.table} data-testid="ats-comparison">
          <caption>
            Before and after: the same measurements on your upload and on each exported file.
          </caption>
          <thead>
            <tr>
              <th scope="col">Measurement</th>
              <th scope="col" className={classes.number}>
                Before (upload)
              </th>
              {types.map((type) => (
                <th key={type} scope="col" className={classes.number}>
                  After ({FILE_TYPE_LABEL[type]})
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} data-measure={row.key}>
                <th scope="row">{row.label}</th>
                <td className={classes.number}>{row.before}</td>
                {types.map((type) => {
                  const after = row.after[type];
                  return (
                    <td
                      key={type}
                      className={`${classes.number} ${after !== row.before ? classes.changed : ""}`}
                      data-after={type}
                    >
                      {after ?? "–"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Checkbox
        label="Also show measurements that are 0 before and after"
        checked={showZero}
        onChange={(event) => setShowZero(event.currentTarget.checked)}
      />

      {remaining.length > 0 ? (
        <div>
          <p className={classes.note}>Still measured in the exported files (not blocking):</p>
          <ul className={classes.chips} aria-label="Findings that remain in the export">
            {remaining.map((title) => (
              <li key={title} className={classes.chip}>
                <UntrustedText as="span" text={title} preserveLineBreaks={false} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {notApplied.length > 0 ? (
        <div data-testid="ats-not-applied">
          <p className={classes.note}>
            Parseability edits you did not accept. The export keeps your decision:
          </p>
          <ul className={classes.chips} aria-label="Edits not applied">
            {notApplied.map((title) => (
              <li key={title} className={classes.chip}>
                <UntrustedText as="span" text={title} preserveLineBreaks={false} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

// ---------------------------------------------------------------- approval

function approvalDate(revision: CvRevisionSummary | null): string {
  return revision?.approved_at ? ` on ${formatDate(revision.approved_at)}` : "";
}

export interface ApprovalStatusProps {
  state: ExportState;
  pendingEdits: number;
}

/** One paragraph (or a warning) that says which revision is approved and what export means. */
export function ApprovalStatus({ state, pendingEdits }: ApprovalStatusProps) {
  const { head, approved, stage } = state;
  if (head === null) return null;
  const undecided =
    pendingEdits > 0
      ? ` ${plural(pendingEdits, "proposed edit")} ${pendingEdits === 1 ? "is" : "are"} still undecided; an undecided edit is not part of a revision.`
      : "";

  if (stage === "approved_older" && approved) {
    return (
      <Notice
        tone="amber"
        role="status"
        title="The approved revision is older than your latest edits"
        data-testid="ats-approval-status"
        data-stage={stage}
      >
        Revision {approved.number} is approved{approvalDate(approved)}. You changed the CV
        afterwards: the current revision is {head.number} and is not approved. An export is made
        from the approved revision {approved.number}. To export your latest edits, approve revision{" "}
        {head.number} first.{undecided}
      </Notice>
    );
  }
  if (stage === "needs_approval") {
    return (
      <Notice
        role="status"
        title={`Revision ${head.number} is not approved yet`}
        data-testid="ats-approval-status"
        data-stage={stage}
      >
        Revision {head.number} is the current revision
        {head.kind === "original" ? " (your file as uploaded, without edits)" : ""}. Read it and
        approve it: only a revision you approved can be exported.{undecided}
      </Notice>
    );
  }
  return (
    <Notice
      tone="green"
      role="status"
      title={`Revision ${head.number} is approved`}
      data-testid="ats-approval-status"
      data-stage={stage}
    >
      You approved revision {head.number}
      {approvalDate(approved)}. It is the current revision.{" "}
      {stage === "exported_current"
        ? "Its exported files and their verification report are below."
        : "It can be exported now."}
      {undecided}
    </Notice>
  );
}

// ---------------------------------------------------------------- link to a board job

function JobLinkSection({
  documentId,
  approved,
}: {
  documentId: number;
  approved: CvRevisionSummary;
}) {
  const jobs = useBoardJobs();
  const link = useLinkRevisionToJob(documentId);
  const unlink = useUnlinkJob(documentId);
  const [picked, setPicked] = useState("");
  const linkedIds = approved.linked_job_ids ?? [];
  const linked = (jobs.data ?? []).filter((job) => linkedIds.includes(job.id));
  const candidates = (jobs.data ?? []).filter((job) => !linkedIds.includes(job.id));
  const pickedId = /^\d+$/.test(picked) ? Number(picked) : null;

  return (
    <section className={classes.section} aria-labelledby="ats-link-title">
      <Title order={2} size="h3" id="ats-link-title" className={classes.sectionTitle}>
        Link to a job on your board
      </Title>
      <p className={classes.lead}>
        Record on a board card that revision {approved.number} is the CV you prepared for it.
      </p>
      {linked.length > 0 ? (
        <ul className={classes.plainList} aria-label="Linked jobs" data-testid="ats-linked-jobs">
          {linked.map((job) => (
            <li key={job.id} className={classes.reviewRow}>
              <span className={classes.reviewText}>
                <ToneBadge tone="green">Linked</ToneBadge>{" "}
                <UntrustedText as="span" text={jobLabel(job)} preserveLineBreaks={false} />{" "}
                <span className={classes.muted}>uses revision {approved.number}</span>
              </span>
              <Button
                variant="subtle"
                size="compact-sm"
                onClick={() => unlink.mutate(job.id)}
                loading={unlink.isPending && unlink.variables === job.id}
                aria-label={`Remove the link to ${jobLabel(job)}`}
              >
                Remove link
              </Button>
            </li>
          ))}
        </ul>
      ) : linkedIds.length > 0 && jobs.isSuccess ? (
        <p className={classes.note}>
          Linked to {plural(linkedIds.length, "job")} that {linkedIds.length === 1 ? "is" : "are"}{" "}
          no longer on your board.
        </p>
      ) : null}
      <ErrorAlert error={unlink.error} title="The link was not removed" />

      {jobs.isPending ? (
        <p className={classes.statusLine} role="status">
          Loading your board jobs…
        </p>
      ) : jobs.isError ? (
        <ErrorAlert
          error={jobs.error}
          title="Your board jobs didn't load"
          onRetry={() => void jobs.refetch()}
          retrying={jobs.isFetching}
        />
      ) : jobs.data.length === 0 ? (
        <p className={classes.note}>
          There is no job on your board yet. Save a role on the Jobs page to link this CV to it.
        </p>
      ) : candidates.length === 0 ? null : (
        <div className={classes.form}>
          <NativeSelect
            label="Job to link"
            value={picked}
            onChange={(event) => setPicked(event.currentTarget.value)}
            data={[
              { value: "", label: "Choose a job…" },
              ...candidates.map((job) => ({ value: String(job.id), label: jobLabel(job) })),
            ]}
          />
          <div className={classes.actions}>
            <Button
              variant="default"
              disabled={pickedId === null}
              loading={link.isPending}
              onClick={() => {
                if (pickedId === null) return;
                link.mutate(
                  { revisionId: approved.id, jobId: pickedId },
                  { onSuccess: () => setPicked("") },
                );
              }}
            >
              Link revision {approved.number} to this job
            </Button>
          </div>
        </div>
      )}
      <ErrorAlert error={link.error} title="The revision was not linked" />
    </section>
  );
}

// ---------------------------------------------------------------- the view

export interface ExportPanelProps {
  review: CvReview;
  revisions: readonly CvRevisionSummary[];
  onOpenEdits: () => void;
}

export function ExportPanel({ review, revisions, onOpenEdits }: ExportPanelProps) {
  const documentId = review.document.id;
  const state = exportState(revisions, review.document);
  const pending = pendingSuggestions(review.suggestions).length;
  const approve = useApproveRevision(documentId);
  const exporter = useExportRevision(documentId);
  const download = useDownloadExport();
  const stored = useCvExportReport(state.approved?.id ?? null, state.hasExport);

  const { toApprove, toExport } = state;
  // The report of the approved revision: the one just made, else the stored one.
  const report =
    exporter.data && exporter.data.revision_id === toExport?.id ? exporter.data : stored.data;
  const notApproved = exporter.error?.code === "revision_not_approved";

  return (
    <div className={classes.stack}>
      <section className={classes.section} aria-labelledby="ats-approve-title">
        <Title order={2} size="h3" id="ats-approve-title" className={classes.sectionTitle}>
          Approve
        </Title>
        <ApprovalStatus state={state} pendingEdits={pending} />
        {review.head_revision && toApprove ? (
          <details className={classes.details}>
            <summary>Read revision {toApprove.number} before you approve it</summary>
            <div className={classes.detailsBody}>
              <div
                className={classes.revisionText}
                tabIndex={0}
                role="region"
                aria-label={`Text of revision ${toApprove.number}`}
              >
                <UntrustedText as="div" text={review.head_revision.text} />
              </div>
            </div>
          </details>
        ) : null}
        <div className={classes.actions}>
          {toApprove ? (
            <Button
              variant={state.primary === "approve" ? "filled" : "default"}
              onClick={() => approve.mutate(toApprove.id)}
              loading={approve.isPending}
            >
              Approve revision {toApprove.number}
            </Button>
          ) : null}
          {pending > 0 ? (
            <Button variant="subtle" onClick={onOpenEdits}>
              Review {plural(pending, "undecided edit")}
            </Button>
          ) : null}
        </div>
        <ErrorAlert error={approve.error} title="The revision was not approved" />
      </section>

      <section className={classes.section} aria-labelledby="ats-export-title">
        <Title order={2} size="h3" id="ats-export-title" className={classes.sectionTitle}>
          Export
        </Title>
        {toExport ? (
          <>
            <p className={classes.lead}>
              Writes revision {toExport.number} as a single-column DOCX and a text-based PDF, then
              reads both files back and measures them again.
            </p>
            <div className={classes.actions}>
              <Button
                variant={state.primary === "export" ? "filled" : "default"}
                onClick={() => exporter.mutate(toExport.id)}
                loading={exporter.isPending}
              >
                {state.hasExport ? "Export again:" : "Export"} approved revision {toExport.number}
              </Button>
            </div>
          </>
        ) : (
          <p className={classes.note} data-testid="ats-export-unavailable">
            Export is available after you approve a revision. Nothing is exported without your
            approval.
          </p>
        )}
        {notApproved ? (
          <Notice
            tone="amber"
            role="status"
            title="This revision is not approved"
            data-testid="ats-export-not-approved"
          >
            {exporter.error?.message} The CV may have changed in another tab; the state above is
            reloaded.
          </Notice>
        ) : (
          <ErrorAlert
            error={exporter.error}
            title="The export didn't work"
            onRetry={() => toExport && exporter.mutate(toExport.id)}
            retrying={exporter.isPending}
          />
        )}
      </section>

      {toExport && state.hasExport && stored.isPending && !report ? (
        <p className={classes.statusLine} role="status">
          Loading the verification report…
        </p>
      ) : null}
      {toExport && !report ? (
        <ErrorAlert
          error={stored.error}
          title="The verification report didn't load"
          onRetry={() => void stored.refetch()}
          retrying={stored.isFetching}
        />
      ) : null}
      {toExport && report ? (
        <>
          <VerificationReport
            report={report}
            revisionNumber={toExport.number}
            downloading={download.isPending ? (download.variables?.file.file_type ?? null) : null}
            onDownload={(file) => download.mutate({ revisionId: toExport.id, file })}
          />
          <ErrorAlert
            error={download.error}
            title="The file didn't download"
            onRetry={() => download.variables && download.mutate(download.variables)}
            retrying={download.isPending}
          />
        </>
      ) : null}

      {state.approved ? <JobLinkSection documentId={documentId} approved={state.approved} /> : null}
    </div>
  );
}
