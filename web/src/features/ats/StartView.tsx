// What: the start of "ATS CV review" (/cv): upload a CV, try a sample CV when the server
//       runs on demo data, and reopen or delete earlier reviews.
// Why: the first action must be obvious: one upload area at the top. Everything else on
//      the page is a way back to work already done.

"use client";

import { Button, Skeleton, Title } from "@mantine/core";
import { useRouter } from "next/navigation";

import {
  EmptyState,
  ErrorAlert,
  LinkButton,
  PageHeader,
  StatusBadge,
  UntrustedText,
} from "@/components";
import { useAuthStatus } from "@/hooks";
import { formatBytes } from "@/lib/files";

import { useAtsRubric, useCvDocuments, useCvFixtures, useReviewFixture } from "./api";
import classes from "./ats.module.css";
import { CvUpload } from "./CvUpload";
import { DeleteReview } from "./DeleteReview";
import { Disclaimer } from "./Disclaimer";
import { FILE_TYPE_LABEL, formatDate, plural } from "./model";
import { RubricSources } from "./Rubric";
import { ToneBadge } from "./ToneBadge";
import type { CvDocument, CvReview } from "./types";

export const CV_PATH = "/cv";

/**
 * `?tab=tailor&listing=7` (and `&job=3` once saved): the job Find jobs' "Tailor my CV" sent,
 * carried to the review that opens, which then shows Tailor to job with that job chosen.
 */
export function carriedQuery(params: { job?: string | null; listing?: string | null }): string {
  const query = new URLSearchParams();
  const fromJob =
    (params.listing && /^\d{1,9}$/.test(params.listing)) ||
    (params.job && /^\d{1,9}$/.test(params.job));
  if (fromJob) query.set("tab", "tailor");
  if (params.listing && /^\d{1,9}$/.test(params.listing)) query.set("listing", params.listing);
  if (params.job && /^\d{1,9}$/.test(params.job)) query.set("job", params.job);
  const text = query.toString();
  return text ? `?${text}` : "";
}

export function reviewPath(documentId: number, query = ""): string {
  return `${CV_PATH}/${documentId}${query}`;
}

/** One line: what the review of this file found, in counts. */
export function describeDocument(document: CvDocument): string {
  if (document.status === "insufficient_text") {
    return "No readable text (a scan or an image). Not reviewed.";
  }
  const parts = [
    `${plural(document.findings_blocking, "finding")} ${document.findings_blocking === 1 ? "blocks" : "block"} parsing`,
    `${document.findings_may_lose_information} may lose information`,
    `${document.findings_cosmetic} cosmetic`,
    document.suggestions_pending > 0
      ? `${plural(document.suggestions_pending, "edit")} to decide`
      : "no edit to decide",
  ];
  return parts.join(" · ");
}

function ReviewRow({ document, query }: { document: CvDocument; query: string }) {
  const pages =
    typeof document.page_count === "number" ? `, ${plural(document.page_count, "page")}` : "";
  return (
    <li className={classes.reviewRow} data-document={document.id}>
      <div className={classes.reviewText}>
        <p className={classes.reviewName}>
          <UntrustedText as="span" text={document.filename} preserveLineBreaks={false} />
          <StatusBadge kind="origin" value={document.data_origin} size="sm" />
          {document.approved_revision_id ? (
            <ToneBadge tone="green">Has an approved revision</ToneBadge>
          ) : null}
        </p>
        <p className={classes.reviewMeta}>
          {FILE_TYPE_LABEL[document.file_type]}, {formatBytes(document.size_bytes)}
          {pages} · reviewed {formatDate(document.created_at)}
        </p>
        <p className={classes.reviewMeta}>{describeDocument(document)}</p>
      </div>
      <div className={classes.actions}>
        <LinkButton
          href={reviewPath(document.id, query)}
          variant="default"
          size="xs"
          aria-label={`Open the review of ${document.filename}`}
        >
          Open review
        </LinkButton>
        <DeleteReview document={document} />
      </div>
    </li>
  );
}

function SampleCvs({ onReviewed }: { onReviewed: (review: CvReview) => void }) {
  const fixtures = useCvFixtures(true);
  const start = useReviewFixture();
  return (
    <section className={classes.section} aria-labelledby="ats-samples-title">
      <div className={classes.badges}>
        <Title order={2} size="h3" id="ats-samples-title" className={classes.sectionTitle}>
          Try a sample CV
        </Title>
        <StatusBadge kind="origin" value="fixture" />
      </div>
      <p className={classes.lead}>
        This server runs on demo data. These CVs are invented (no real person) and are reviewed
        exactly like an upload.
      </p>
      <ErrorAlert
        error={fixtures.error}
        title="The sample CVs didn't load"
        onRetry={() => void fixtures.refetch()}
        retrying={fixtures.isFetching}
      />
      <ErrorAlert error={start.error} title="The sample review didn't start" />
      {fixtures.isPending ? (
        <Skeleton height={56} radius="md" />
      ) : (
        <ul className={classes.plainList} aria-label="Sample CVs">
          {(fixtures.data ?? []).map((fixture) => (
            <li key={fixture.name} className={classes.reviewRow}>
              <div className={classes.reviewText}>
                <p className={classes.reviewName}>{fixture.title}</p>
                <p className={classes.reviewMeta}>{fixture.description}</p>
              </div>
              <Button
                variant="default"
                size="xs"
                onClick={() => start.mutate(fixture.name, { onSuccess: onReviewed })}
                loading={start.isPending && start.variables === fixture.name}
                disabled={start.isPending}
                aria-label={`Review the sample: ${fixture.title}`}
              >
                Review this sample
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export interface StartViewProps {
  /** `?job=` / `?listing=` the page was opened with (from the Jobs page). */
  job?: string | null;
  listing?: string | null;
}

export function StartView({ job = null, listing = null }: StartViewProps) {
  const router = useRouter();
  const status = useAuthStatus();
  const documents = useCvDocuments();
  const rubric = useAtsRubric();
  const query = carriedQuery({ job, listing });
  const open = (review: CvReview): void => router.push(reviewPath(review.document.id, query));

  return (
    <>
      <PageHeader
        title="CV Studio"
        description="See what an applicant tracking system reads from your CV, fix what gets lost, and export a version that was read back and measured."
      />
      <div className={classes.stack}>
        {query ? (
          <p className={classes.statusLine} role="status" data-testid="ats-carried-job">
            You came here from a job. Upload or open a CV: it opens on “Tailor to job” with that job
            chosen.
          </p>
        ) : null}

        <section className={classes.section} aria-labelledby="ats-upload-title">
          <Title order={2} size="h3" id="ats-upload-title" className={classes.sectionTitle}>
            Start with your CV
          </Title>
          <CvUpload label="Upload your CV" onReviewed={open} />
          <Disclaimer text={rubric.data?.disclaimer} />
        </section>

        {status.data?.offline_mode ? <SampleCvs onReviewed={open} /> : null}

        <section className={classes.section} aria-labelledby="ats-reviews-title">
          <Title order={2} size="h3" id="ats-reviews-title" className={classes.sectionTitle}>
            Earlier reviews
          </Title>
          {documents.isPending ? (
            <div role="status" aria-label="Loading your reviews">
              <Skeleton height={72} radius="md" />
            </div>
          ) : documents.isError ? (
            <ErrorAlert
              error={documents.error}
              title="Your reviews didn't load"
              onRetry={() => void documents.refetch()}
              retrying={documents.isFetching}
            />
          ) : documents.data.length === 0 ? (
            <EmptyState
              headingLevel={3}
              title="No CV reviewed yet"
              description="Upload a PDF or DOCX above. You will see the extracted text, the detected sections and each problem with its location and a proposed fix."
            />
          ) : (
            <ul className={classes.plainList} aria-label="Earlier reviews">
              {documents.data.map((document) => (
                <ReviewRow key={document.id} document={document} query={query} />
              ))}
            </ul>
          )}
        </section>

        {rubric.data ? (
          <section className={classes.section} aria-labelledby="ats-sources-title">
            <Title order={2} size="h3" id="ats-sources-title" className={classes.sectionTitle}>
              What the checks are based on
            </Title>
            <details className={classes.details}>
              <summary>
                {plural(rubric.data.checks.length, "check")} from{" "}
                {plural(rubric.data.sources.length, "vendor page")}
              </summary>
              <div className={classes.detailsBody}>
                <RubricSources rubric={rubric.data} />
              </div>
            </details>
          </section>
        ) : null}
      </div>
    </>
  );
}
