// What: CV Studio for one uploaded CV (/cv/<document id>): the header (Upload CV, Export CV)
//       and three tabs — ATS review (the page next to the readability review), Tailor to job,
//       and Versions (edits, revisions, approve and export).
// Why: everything shown is server state, and the address carries the rest (which tab, which
//      issue is open, whether the extracted text is open, which lines are highlighted, which
//      job is compared), so a refresh or a shared link shows the same thing. Addresses of the
//      earlier five-tab page still open the matching tab. A file without text gets the
//      explanation instead of the tabs.

"use client";

import { ActionIcon, Drawer, Menu, Skeleton, Tabs } from "@mantine/core";
import { IconDots, IconLayoutList, IconTrash } from "@tabler/icons-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";

import { EmptyState, ErrorAlert, Icon, LinkButton, PageHeader, StatusBadge } from "@/components";

import { useCvReview, useCvRevisions } from "./api";
import ats from "./ats.module.css";
import classes from "./studio.module.css";
import { DeleteReview } from "./DeleteReview";
import { DocumentPreview } from "./DocumentPreview";
import { EditsPanel } from "./EditsPanel";
import { ExportCvMenu, UploadCvButton } from "./ExportCvMenu";
import { ExportPanel } from "./ExportPanel";
import { ExtractedText, TEXT_VIEWS, type TextView } from "./ExtractedText";
import {
  exportState,
  formatLineRange,
  parseLineRange,
  pendingSuggestions,
  plural,
  readability,
  type LineRange,
} from "./model";
import { ReadabilityPanel } from "./ReadabilityPanel";
import { ScannedNotice } from "./ScannedNotice";
import { CV_PATH, carriedQuery, reviewPath } from "./StartView";
import { TailoringPanel } from "./TailoringPanel";
import type { CvReview, CvRevisionSummary } from "./types";

export const REVIEW_TABS = ["ats", "tailor", "versions"] as const;
export type ReviewTab = (typeof REVIEW_TABS)[number];

/** The earlier page's tab names, so old addresses and bookmarks still work. */
const LEGACY_TABS: Record<string, ReviewTab> = {
  findings: "ats",
  text: "ats",
  edits: "versions",
  export: "versions",
  tailoring: "tailor",
};

export function parseTab(value: string | null | undefined): ReviewTab {
  const text = value ?? "";
  if ((REVIEW_TABS as readonly string[]).includes(text)) return text as ReviewTab;
  return LEGACY_TABS[text] ?? "ats";
}

function parseView(value: string | null | undefined): TextView {
  return (TEXT_VIEWS as readonly string[]).includes(value ?? "") ? (value as TextView) : "parser";
}

/** `?issue=` is a finding key; "none" means every issue is closed. */
const ISSUE_KEY = /^[\w:.-]{1,120}$/;
function parseIssue(value: string | null): string | null | undefined {
  if (value === "none") return null;
  return value !== null && ISSUE_KEY.test(value) ? value : undefined;
}

/** What the address carries. Changing it never loses server state. */
export interface ReviewLocation {
  tab: ReviewTab;
  /** The open issue: a key, null for none, undefined for "the first issue". */
  issue?: string | null;
  /** The extracted text is open (in a side panel). */
  extracted?: boolean;
  view: TextView;
  highlight: LineRange | null;
  /** `?job=` / `?listing=`: the job the page was opened for. */
  job: string | null;
  listing: string | null;
  /** `?compare=`: the board job the CV is compared with. */
  comparedJobId: number | null;
}

export type ReviewLocationPatch = Partial<
  Pick<ReviewLocation, "tab" | "issue" | "extracted" | "view" | "highlight" | "comparedJobId">
>;

export interface ReviewScreenProps {
  review: CvReview;
  revisions: readonly CvRevisionSummary[];
  revisionsError?: unknown;
  onRetryRevisions?: () => void;
  location: ReviewLocation;
  onNavigate: (patch: ReviewLocationPatch) => void;
  /** Opens another review (after Upload CV). */
  onOpenReview?: (review: CvReview) => void;
  /** After this review was deleted. */
  onDeleted?: () => void;
  /** `?listing=…&job=…` kept on the way back to all reviews. */
  query?: string;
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
    <p className={ats.statusLine} data-testid="ats-status" role="status">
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

function scrollToSection(id: string): void {
  const target = document.getElementById(id);
  target?.scrollIntoView({ behavior: "smooth", block: "start" });
  target?.focus({ preventScroll: true });
}

/** More actions of the header: all reviews, delete this review. */
function MoreActions({
  review,
  query,
  onDeleted,
}: {
  review: CvReview;
  query: string;
  onDeleted?: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  return (
    <>
      <Menu position="bottom-end">
        <Menu.Target>
          <ActionIcon variant="default" size="lg" aria-label="More actions for this CV">
            <Icon icon={IconDots} size={20} />
          </ActionIcon>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Item
            component="a"
            href={CV_PATH + query}
            leftSection={<Icon icon={IconLayoutList} size={16} />}
          >
            All reviews
          </Menu.Item>
          <Menu.Item
            color="red"
            leftSection={<Icon icon={IconTrash} size={16} />}
            onClick={() => setDeleting(true)}
          >
            Delete this review
          </Menu.Item>
        </Menu.Dropdown>
      </Menu>
      <DeleteReview
        document={review.document}
        opened={deleting}
        onClose={() => setDeleting(false)}
        onDeleted={onDeleted}
      />
    </>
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
  onOpenReview,
  onDeleted,
  query = "",
}: ReviewScreenProps) {
  const pending = pendingSuggestions(review.suggestions).length;
  const { issues } = readability(review.rubric, review.findings);
  const selectedKey =
    location.issue === undefined
      ? (issues[0]?.key ?? null)
      : issues.some((finding) => finding.key === location.issue)
        ? location.issue
        : null;
  const selected = issues.find((finding) => finding.key === selectedKey) ?? null;
  const go = (tab: ReviewTab) => () => onNavigate({ tab });
  const document = review.document;

  return (
    // A workspace page: it fills the window and its panes scroll on their own
    // (data-fill-viewport / data-fill, see shell.module.css).
    <Tabs
      value={location.tab}
      onChange={(value) => onNavigate({ tab: parseTab(value) })}
      keepMounted={false}
      data-fill-viewport
    >
      <PageHeader
        title="CV Studio"
        breadcrumbs={[{ label: "CV Studio", href: CV_PATH + query }, { label: document.filename }]}
        meta={
          document.data_origin === "fixture" ? (
            <StatusBadge kind="origin" value={document.data_origin} />
          ) : null
        }
        secondaryActions={
          <>
            <MoreActions review={review} query={query} onDeleted={onDeleted} />
            <UploadCvButton onReviewed={(next) => onOpenReview?.(next)} />
          </>
        }
        action={
          <ExportCvMenu review={review} revisions={revisions} onOpenVersions={go("versions")} />
        }
        tabs={
          <Tabs.List aria-label="CV Studio">
            <Tabs.Tab value="ats">ATS review</Tabs.Tab>
            <Tabs.Tab value="tailor">Tailor to job</Tabs.Tab>
            <Tabs.Tab
              value="versions"
              aria-label={pending > 0 ? `Versions ${pending}: to decide` : undefined}
            >
              Versions
              {pending > 0 ? " " : null}
              {pending > 0 ? (
                <span className={classes.tabCount} aria-hidden="true">
                  {pending}
                </span>
              ) : null}
            </Tabs.Tab>
          </Tabs.List>
        }
      />

      <Tabs.Panel value="ats" data-fill>
        <div className={classes.studio}>
          <DocumentPreview review={review} selected={selected} />
          <ReadabilityPanel
            review={review}
            selectedKey={selectedKey}
            onSelect={(key) => onNavigate({ issue: key })}
            onShowLines={(range) => onNavigate({ extracted: true, highlight: range })}
            onOpenExtracted={() => onNavigate({ extracted: true })}
            onOpenVersions={go("versions")}
            onOpenTailor={go("tailor")}
          />
        </div>
        <Drawer
          opened={Boolean(location.extracted)}
          onClose={() => onNavigate({ extracted: false, highlight: null })}
          title="Extracted text"
          position="right"
          size="xl"
          closeButtonProps={{ "aria-label": "Close the extracted text" }}
        >
          <ExtractedText
            review={review}
            view={location.view}
            onViewChange={(view) => onNavigate({ view })}
            highlight={location.highlight}
            onClearHighlight={() => onNavigate({ highlight: null })}
          />
        </Drawer>
      </Tabs.Panel>
      <Tabs.Panel value="tailor" data-fill>
        <div className={classes.tabBody}>
          <TailoringPanel
            review={review}
            jobParam={location.job}
            listingParam={location.listing}
            comparedJobId={location.comparedJobId}
            onCompare={(jobId) => onNavigate({ comparedJobId: jobId })}
          />
        </div>
      </Tabs.Panel>
      <Tabs.Panel value="versions" data-fill>
        <div className={classes.versions} data-fill>
          <ReviewStatus review={review} revisions={revisions} />
          <div className={classes.versionsGrid}>
            <div className={classes.versionsMain}>
              <EditsPanel
                review={review}
                revisions={revisions}
                revisionsError={revisionsError}
                onRetryRevisions={onRetryRevisions}
                onOpenExport={() => scrollToSection("ats-approve-title")}
                onOpenTailoring={go("tailor")}
              />
            </div>
            <div className={classes.versionsSide}>
              <ExportPanel
                review={review}
                revisions={revisions}
                onOpenEdits={() => scrollToSection("ats-edits-status")}
              />
            </div>
          </div>
        </div>
      </Tabs.Panel>
    </Tabs>
  );
}

/** The header while the review is loading, missing or failed. */
function PlainHeader() {
  return (
    <PageHeader
      title="CV Studio"
      breadcrumbs={[{ label: "CV Studio", href: CV_PATH }, { label: "CV" }]}
      description="See what an applicant tracking system reads from your CV, and fix what gets lost."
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
  const rawTab = searchParams.get("tab");
  const location: ReviewLocation = {
    tab: parseTab(rawTab),
    issue: parseIssue(searchParams.get("issue")),
    // The earlier "Extracted text" tab opens the side panel.
    extracted: searchParams.get("extracted") === "1" || rawTab === "text",
    view: parseView(searchParams.get("order")),
    highlight: parseLineRange(searchParams.get("lines")),
    job: searchParams.get("job"),
    listing: searchParams.get("listing"),
    comparedJobId: compare !== null && /^\d{1,9}$/.test(compare) ? Number(compare) : null,
  };
  const query = carriedQuery({ job: location.job, listing: location.listing });

  const navigate = useCallback(
    (patch: ReviewLocationPatch): void => {
      const next = new URLSearchParams(searchParams.toString());
      const set = (key: string, value: string | null): void => {
        if (value === null) next.delete(key);
        else next.set(key, value);
      };
      if (patch.tab !== undefined) set("tab", patch.tab === "ats" ? null : patch.tab);
      if (patch.tab === undefined && next.get("tab") === "text") set("tab", null);
      if (patch.issue !== undefined) set("issue", patch.issue === null ? "none" : patch.issue);
      if (patch.extracted !== undefined) set("extracted", patch.extracted ? "1" : null);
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
        <PlainHeader />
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
        <PlainHeader />
        <div role="status" aria-label="Loading the review" className={ats.stack}>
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
        <PlainHeader />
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
        <PageHeader
          title="CV Studio"
          breadcrumbs={[
            { label: "CV Studio", href: CV_PATH + query },
            { label: data.document.filename },
          ]}
          secondaryActions={
            <LinkButton href={CV_PATH + query} variant="default">
              All reviews
            </LinkButton>
          }
        />
        <ScannedNotice
          info={data.insufficient_text}
          onReviewed={(next) => router.push(reviewPath(next.document.id, query))}
        />
      </>
    );
  }
  return (
    <ReviewScreen
      review={data}
      revisions={revisions.data ?? []}
      revisionsError={revisions.error}
      onRetryRevisions={() => void revisions.refetch()}
      location={location}
      onNavigate={navigate}
      onOpenReview={(next) => router.push(reviewPath(next.document.id, query))}
      onDeleted={() => router.push(CV_PATH + query)}
      query={query}
    />
  );
}
