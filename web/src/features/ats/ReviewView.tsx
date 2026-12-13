// What: the review of one uploaded CV (/cv/<document id>): a status line, then five views —
//       Findings, Extracted text, Edits, Tailor to a job, Approve & export.
// Why: everything shown is server state, and the address carries the rest (which view,
//      which lines are highlighted, which job is compared), so a refresh or a shared link
//      shows the same thing. A file without text gets the explanation instead of the views.

"use client";

import { Skeleton, Tabs } from "@mantine/core";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

import {
  EmptyState,
  ErrorAlert,
  LinkButton,
  PageHeader,
  StatusBadge,
  UntrustedText,
} from "@/components";
import { formatBytes } from "@/lib/files";

import { useCvReview, useCvRevisions } from "./api";
import classes from "./ats.module.css";
import { DeleteReview } from "./DeleteReview";
import { EditsPanel } from "./EditsPanel";
import { ExportPanel } from "./ExportPanel";
import { ExtractedText, TEXT_VIEWS, type TextView } from "./ExtractedText";
import { FindingsPanel } from "./FindingsPanel";
import {
  FILE_TYPE_LABEL,
  exportState,
  formatDate,
  formatLineRange,
  parseLineRange,
  pendingSuggestions,
  plural,
  type LineRange,
} from "./model";
import { ScannedNotice } from "./ScannedNotice";
import { CV_PATH, carriedQuery, reviewPath } from "./StartView";
import { TailoringPanel } from "./TailoringPanel";
import type { CvReview, CvRevisionSummary } from "./types";

export const REVIEW_TABS = ["findings", "text", "edits", "tailoring", "export"] as const;
export type ReviewTab = (typeof REVIEW_TABS)[number];

export function parseTab(value: string | null | undefined): ReviewTab {
  return (REVIEW_TABS as readonly string[]).includes(value ?? "")
    ? (value as ReviewTab)
    : "findings";
}

function parseView(value: string | null | undefined): TextView {
  return (TEXT_VIEWS as readonly string[]).includes(value ?? "") ? (value as TextView) : "parser";
}

/** What the address carries. Changing it never loses server state. */
export interface ReviewLocation {
  tab: ReviewTab;
  view: TextView;
  highlight: LineRange | null;
  /** `?job=` / `?listing=`: the job the page was opened for. */
  job: string | null;
  listing: string | null;
  /** `?compare=`: the board job the CV is compared with. */
  comparedJobId: number | null;
}

export type ReviewLocationPatch = Partial<
  Pick<ReviewLocation, "tab" | "view" | "highlight" | "comparedJobId">
>;

export interface ReviewScreenProps {
  review: CvReview;
  revisions: readonly CvRevisionSummary[];
  revisionsError?: unknown;
  onRetryRevisions?: () => void;
  location: ReviewLocation;
  onNavigate: (patch: ReviewLocationPatch) => void;
}

/** The status line: which revision is current, which is approved, what waits. */
export function ReviewStatus({
  review,
  revisions,
}: Pick<ReviewScreenProps, "review" | "revisions">) {
  const state = exportState(revisions, review.document);
  const pending = pendingSuggestions(review.suggestions).length;
  const head = state.head ?? review.head_revision ?? null;
  if (head === null) return null;
  return (
    <p className={classes.statusLine} data-testid="ats-status" role="status">
      <strong>Current revision: {head.number}</strong>
      {head.kind === "original" ? " (your file as uploaded)" : ""}
      {" · "}
      {state.approved ? (
        state.approved.id === head.id ? (
          <strong>approved</strong>
        ) : (
          <strong>approved revision: {state.approved.number} (older than the current one)</strong>
        )
      ) : (
        "no revision approved yet"
      )}
      {" · "}
      {pending > 0 ? `${plural(pending, "edit")} to decide` : "no edit to decide"}
      {" · the original is kept"}
    </p>
  );
}

/** The review without data loading or routing: everything it needs comes in as props. */
export function ReviewScreen({
  review,
  revisions,
  revisionsError,
  onRetryRevisions,
  location,
  onNavigate,
}: ReviewScreenProps) {
  const pending = pendingSuggestions(review.suggestions).length;
  const go = (tab: ReviewTab) => () => onNavigate({ tab });

  return (
    <div className={classes.stack}>
      <ReviewStatus review={review} revisions={revisions} />
      <Tabs
        value={location.tab}
        onChange={(value) => onNavigate({ tab: parseTab(value) })}
        keepMounted={false}
      >
        <Tabs.List aria-label="Parts of the review" mb="lg">
          <Tabs.Tab value="findings">Findings ({review.findings.length})</Tabs.Tab>
          <Tabs.Tab value="text">Extracted text</Tabs.Tab>
          <Tabs.Tab value="edits">Edits{pending > 0 ? ` (${pending} to decide)` : ""}</Tabs.Tab>
          <Tabs.Tab value="tailoring">Tailor to a job</Tabs.Tab>
          <Tabs.Tab value="export">Approve &amp; export</Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="findings">
          <FindingsPanel
            review={review}
            pendingEdits={pending}
            onShowLines={(range) => onNavigate({ tab: "text", highlight: range })}
            onOpenEdits={go("edits")}
            onOpenTailoring={go("tailoring")}
            onOpenExport={go("export")}
          />
        </Tabs.Panel>
        <Tabs.Panel value="text">
          <ExtractedText
            review={review}
            view={location.view}
            onViewChange={(view) => onNavigate({ view })}
            highlight={location.highlight}
            onClearHighlight={() => onNavigate({ highlight: null })}
          />
        </Tabs.Panel>
        <Tabs.Panel value="edits">
          <EditsPanel
            review={review}
            revisions={revisions}
            revisionsError={revisionsError}
            onRetryRevisions={onRetryRevisions}
            onOpenExport={go("export")}
            onOpenTailoring={go("tailoring")}
          />
        </Tabs.Panel>
        <Tabs.Panel value="tailoring">
          <TailoringPanel
            review={review}
            jobParam={location.job}
            listingParam={location.listing}
            comparedJobId={location.comparedJobId}
            onCompare={(jobId) => onNavigate({ comparedJobId: jobId })}
          />
        </Tabs.Panel>
        <Tabs.Panel value="export">
          <ExportPanel review={review} revisions={revisions} onOpenEdits={go("edits")} />
        </Tabs.Panel>
      </Tabs>
    </div>
  );
}

function ReviewHeader({ review, query }: { review: CvReview | null; query: string }) {
  const router = useRouter();
  const document = review?.document ?? null;
  const pages =
    document && typeof document.page_count === "number"
      ? `, ${plural(document.page_count, "page")}`
      : "";
  return (
    <PageHeader
      title="CV Studio"
      breadcrumbs={[{ label: "CV Studio", href: "/cv" }, { label: document?.filename ?? "CV" }]}
      meta={document ? <StatusBadge kind="origin" value={document.data_origin} /> : null}
      description={
        document ? (
          <>
            <UntrustedText
              as="span"
              text={document.filename}
              className={classes.fileName}
              preserveLineBreaks={false}
            />{" "}
            · {FILE_TYPE_LABEL[document.file_type]}, {formatBytes(document.size_bytes)}
            {pages} · reviewed {formatDate(document.created_at)}
          </>
        ) : (
          "See what an applicant tracking system reads from your CV, and fix what gets lost."
        )
      }
      secondaryActions={
        <>
          {document ? (
            <DeleteReview document={document} onDeleted={() => router.push(CV_PATH + query)} />
          ) : null}
          <LinkButton href={CV_PATH + query} variant="default">
            All reviews
          </LinkButton>
        </>
      }
    />
  );
}

export interface ReviewViewProps {
  /** The `[documentId]` part of the address, as written. */
  documentId: string;
}

export function ReviewView({ documentId }: ReviewViewProps) {
  const id = /^\d{1,9}$/.test(documentId) ? Number(documentId) : null;
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const review = useCvReview(id);
  const hasText = review.data !== undefined && !review.data.insufficient_text;
  const revisions = useCvRevisions(id ?? 0, id !== null && hasText);

  const compare = searchParams.get("compare");
  const location: ReviewLocation = {
    tab: parseTab(searchParams.get("tab")),
    view: parseView(searchParams.get("order")),
    highlight: parseLineRange(searchParams.get("lines")),
    job: searchParams.get("job"),
    listing: searchParams.get("listing"),
    comparedJobId: compare !== null && /^\d{1,9}$/.test(compare) ? Number(compare) : null,
  };
  const query = carriedQuery(location);

  const navigate = useCallback(
    (patch: ReviewLocationPatch): void => {
      const next = new URLSearchParams(searchParams.toString());
      const set = (key: string, value: string | null): void => {
        if (value === null) next.delete(key);
        else next.set(key, value);
      };
      if (patch.tab !== undefined) set("tab", patch.tab === "findings" ? null : patch.tab);
      if (patch.view !== undefined) set("order", patch.view === "parser" ? null : patch.view);
      if (patch.highlight !== undefined) {
        set("lines", patch.highlight === null ? null : formatLineRange(patch.highlight));
      }
      if (patch.comparedJobId !== undefined) {
        set("compare", patch.comparedJobId === null ? null : String(patch.comparedJobId));
      }
      const text = next.toString();
      router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
    },
    [pathname, router, searchParams],
  );

  if (id === null || (review.isError && review.error.isNotFound)) {
    return (
      <>
        <ReviewHeader review={null} query={query} />
        <EmptyState
          title="This review doesn't exist"
          description="It may have been deleted, or the address is wrong. Your other reviews are on the start page."
          action={<LinkButton href={CV_PATH + query}>Go to all reviews</LinkButton>}
        />
      </>
    );
  }
  if (review.isPending) {
    return (
      <>
        <ReviewHeader review={null} query={query} />
        <div role="status" aria-label="Loading the review" className={classes.stack}>
          <Skeleton height={20} width="60%" />
          <Skeleton height={36} />
          <Skeleton height={220} radius="md" />
        </div>
      </>
    );
  }
  if (review.isError) {
    return (
      <>
        <ReviewHeader review={null} query={query} />
        <ErrorAlert
          error={review.error}
          title="The review didn't load"
          onRetry={() => void review.refetch()}
          retrying={review.isFetching}
        />
      </>
    );
  }

  const data = review.data;
  if (data.insufficient_text) {
    return (
      <>
        <ReviewHeader review={data} query={query} />
        <ScannedNotice
          info={data.insufficient_text}
          onReviewed={(next) => router.push(reviewPath(next.document.id, query))}
        />
      </>
    );
  }
  return (
    <>
      <ReviewHeader review={data} query={query} />
      <ReviewScreen
        review={data}
        revisions={revisions.data ?? []}
        revisionsError={revisions.error}
        onRetryRevisions={() => void revisions.refetch()}
        location={location}
        onNavigate={navigate}
      />
    </>
  );
}
