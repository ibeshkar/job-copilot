// What: the left half of CV Studio's ATS review: the uploaded CV as a page, with the place of
//       the selected issue highlighted. A PDF is drawn with pdf.js (loaded only here); a Word
//       file, or a PDF that cannot be drawn, shows its text in the order a parser reads it.
// Why: an issue is easier to understand where it sits on the page. Highlights come only from
//      the server's boxes, which exist only where the excerpt was found exactly in the file,
//      so an issue without an exact place is never marked somewhere approximate.

"use client";

import { ActionIcon, Skeleton, VisuallyHidden } from "@mantine/core";
import {
  IconChevronLeft,
  IconChevronRight,
  IconFileText,
  IconMessage2,
  IconMinus,
  IconPlus,
} from "@tabler/icons-react";
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";

import { Icon, UntrustedText } from "@/components";

import { useCvOriginalPdf } from "./api";
import classes from "./studio.module.css";
import { findingLineRange, nextZoom, pageRect, ZOOM_STEPS, type Zoom } from "./model";
import { isCancelled, openPdf, type PdfFile } from "./pdf";
import type { CvFinding, CvReview } from "./types";

// ---------------------------------------------------------------- pdf.js state

interface Opened {
  data: ArrayBuffer | undefined;
  file: PdfFile | null;
  failed: boolean;
}

/** The PDF opened with pdf.js, or `failed` when pdf.js could not read it. */
function useOpenedPdf(data: ArrayBuffer | undefined): Opened {
  const [opened, setOpened] = useState<Opened>({ data: undefined, file: null, failed: false });
  useEffect(() => {
    if (!data) return;
    let current = true;
    let file: PdfFile | null = null;
    openPdf(data).then(
      (result) => {
        if (current) {
          file = result;
          setOpened({ data, file: result, failed: false });
        } else {
          result.destroy();
        }
      },
      () => {
        if (current) setOpened({ data, file: null, failed: true });
      },
    );
    return () => {
      current = false;
      file?.destroy();
    };
  }, [data]);
  return opened.data === data ? opened : { data, file: null, failed: false };
}

// ---------------------------------------------------------------- toolbar

interface ToolbarProps {
  fileName: string;
  zoom?: { value: Zoom; onChange: (zoom: Zoom) => void };
  pages?: { current: number; count: number; onChange: (page: number) => void };
  label?: string;
}

function PreviewToolbar({ fileName, zoom, pages, label }: ToolbarProps) {
  return (
    <div className={classes.toolbar} role="toolbar" aria-label="Page preview">
      <span className={classes.toolbarFile}>
        <Icon icon={IconFileText} size={20} />
        <span className={classes.toolbarFileName} title={fileName}>
          <UntrustedText as="span" text={fileName} preserveLineBreaks={false} />
        </span>
      </span>
      {label ? <span className={classes.toolbarLabel}>{label}</span> : null}
      {zoom ? (
        <span className={classes.toolbarGroup}>
          <ActionIcon
            variant="default"
            size="md"
            aria-label="Zoom out"
            disabled={zoom.value === ZOOM_STEPS[0]}
            onClick={() => zoom.onChange(nextZoom(zoom.value, -1))}
          >
            <Icon icon={IconMinus} size={16} />
          </ActionIcon>
          <span className={classes.toolbarValue} aria-live="polite">
            <VisuallyHidden>Zoom </VisuallyHidden>
            {zoom.value}%
          </span>
          <ActionIcon
            variant="default"
            size="md"
            aria-label="Zoom in"
            disabled={zoom.value === ZOOM_STEPS[ZOOM_STEPS.length - 1]}
            onClick={() => zoom.onChange(nextZoom(zoom.value, 1))}
          >
            <Icon icon={IconPlus} size={16} />
          </ActionIcon>
        </span>
      ) : null}
      {pages ? (
        <span className={classes.toolbarGroup}>
          <ActionIcon
            variant="subtle"
            color="gray"
            size="md"
            aria-label="Previous page"
            disabled={pages.current <= 1}
            onClick={() => pages.onChange(pages.current - 1)}
          >
            <Icon icon={IconChevronLeft} size={16} />
          </ActionIcon>
          <span className={classes.toolbarValue} aria-live="polite">
            <VisuallyHidden>Page </VisuallyHidden>
            {pages.current} / {pages.count}
          </span>
          <ActionIcon
            variant="subtle"
            color="gray"
            size="md"
            aria-label="Next page"
            disabled={pages.current >= pages.count}
            onClick={() => pages.onChange(pages.current + 1)}
          >
            <Icon icon={IconChevronRight} size={16} />
          </ActionIcon>
        </span>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- PDF page

interface PdfPageProps {
  file: PdfFile;
  pageNumber: number;
  pageCount: number;
  size: { width: number; height: number };
  zoom: Zoom;
  boxes: readonly (readonly number[])[];
  fileName: string;
  issueTitle: string | null;
  onFailed: () => void;
}

function PdfPage({
  file,
  pageNumber,
  pageCount,
  size,
  zoom,
  boxes,
  fileName,
  issueTitle,
  onFailed,
}: PdfPageProps) {
  const frame = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [cssWidth, setCssWidth] = useState(0);

  useEffect(() => {
    const element = frame.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? 0;
      setCssWidth(Math.round(width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const target = canvas.current;
    if (!target || cssWidth === 0) return;
    file.render(pageNumber, target, cssWidth).catch((error: unknown) => {
      if (!isCancelled(error)) onFailed();
    });
  }, [file, pageNumber, cssWidth, onFailed]);

  const rects = boxes.flatMap((box) => {
    const rect = pageRect(box, size);
    return rect ? [rect] : [];
  });
  const first = rects[0];
  const style: CSSProperties = { width: `${zoom}%`, aspectRatio: `${size.width} / ${size.height}` };

  return (
    <div ref={frame} className={classes.page} style={style} data-testid="cv-preview-page">
      <canvas
        ref={canvas}
        className={classes.canvas}
        role="img"
        aria-label={`Page ${pageNumber} of ${pageCount} of ${fileName}`}
      />
      {rects.map((rect, index) => (
        <span
          key={index}
          className={classes.highlight}
          aria-hidden="true"
          data-testid="cv-highlight"
          style={{
            left: `${rect.left}%`,
            top: `${rect.top}%`,
            width: `${rect.width}%`,
            height: `${rect.height}%`,
          }}
        />
      ))}
      {first ? (
        <span
          className={classes.marker}
          aria-hidden="true"
          style={{
            left: `min(${first.left + first.width}% + 0.375rem, calc(100% - 1.5rem))`,
            top: `${first.top}%`,
          }}
        >
          <Icon icon={IconMessage2} size={16} />
        </span>
      ) : null}
      {first && issueTitle ? (
        <VisuallyHidden>
          Highlighted on this page: {issueTitle} ({rects.length}{" "}
          {rects.length === 1 ? "place" : "places"}).
        </VisuallyHidden>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- reading order "page"

interface ReadingOrderPageProps {
  review: CvReview;
  selected: CvFinding | null;
  reason: string;
}

/** The parser-order text laid out as a page; the selected issue's lines are highlighted. */
export function ReadingOrderPage({ review, selected, reason }: ReadingOrderPageProps) {
  const range = selected ? findingLineRange(selected.location) : null;
  return (
    <div className={classes.textPageWrap}>
      <p className={classes.previewNote}>{reason}</p>
      <ol
        className={classes.textPage}
        aria-label="Your CV in the order a parser reads it"
        data-testid="cv-reading-order-page"
      >
        {review.reading_order.map((line) => {
          const marked = range !== null && line.index >= range.start && line.index <= range.end;
          return (
            <li
              key={line.index}
              className={classes.textLine}
              data-highlighted={marked || undefined}
            >
              <UntrustedText as="span" text={line.text} preserveLineBreaks={false} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}

// ---------------------------------------------------------------- the preview

export interface DocumentPreviewProps {
  review: CvReview;
  /** The issue open in the review panel: its boxes are highlighted. */
  selected: CvFinding | null;
}

export function DocumentPreview({ review, selected }: DocumentPreviewProps) {
  const document = review.document;
  const isPdf = document.file_type === "pdf";
  const pdf = useCvOriginalPdf(document.id, isPdf);
  const opened = useOpenedPdf(pdf.data);
  const [renderFailed, setRenderFailed] = useState(false);
  const onRenderFailed = useCallback(() => setRenderFailed(true), []);
  const [zoom, setZoom] = useState<Zoom>(100);
  // The page the user turned to, for the issue that was open then. Opening another issue
  // with a place on the page shows that page instead.
  const [turned, setTurned] = useState<{ key: string | null; page: number }>({
    key: null,
    page: 1,
  });

  const selectedKey = selected?.key ?? null;
  const pageCount = opened.file?.pageCount ?? (review.pages.length || 1);
  const wanted = turned.key === selectedKey ? turned.page : (selected?.page ?? turned.page);
  const pageNumber = Math.min(Math.max(wanted, 1), pageCount);
  const turnTo = (page: number): void => setTurned({ key: selectedKey, page });

  const failed = isPdf && (pdf.isError || opened.failed || renderFailed);
  if (!isPdf || failed) {
    return (
      <section className={classes.preview} aria-label="Your CV">
        <PreviewToolbar fileName={document.filename} label="Reading order" />
        <div className={classes.lane} role="region" aria-label="CV page" tabIndex={0}>
          <ReadingOrderPage
            review={review}
            selected={selected}
            reason={
              isPdf
                ? "The page could not be drawn here, so this is its text in the order a parser reads it."
                : "A Word file has no fixed pages: this is its text in the order a parser reads it."
            }
          />
        </div>
      </section>
    );
  }

  const info = review.pages.find((page) => page.number === pageNumber) ?? review.pages[0];
  const size = { width: info?.width ?? 595.3, height: info?.height ?? 841.9 };
  const boxes = selected && selected.page === pageNumber ? (selected.boxes ?? []) : [];
  const unmarked =
    selected !== null && (selected.boxes ?? []).length === 0
      ? "This issue is not marked on the page: it has no single exact place in the file."
      : selected !== null && selected.page !== pageNumber
        ? `This issue is marked on page ${selected.page}.`
        : null;

  return (
    <section className={classes.preview} aria-label="Your CV">
      <PreviewToolbar
        fileName={document.filename}
        zoom={{ value: zoom, onChange: setZoom }}
        pages={{ current: pageNumber, count: pageCount, onChange: turnTo }}
      />
      {unmarked ? (
        <p className={classes.previewNote} role="status" data-testid="cv-preview-unmarked">
          {unmarked}
        </p>
      ) : null}
      <div className={classes.lane} role="region" aria-label="CV page" tabIndex={0}>
        {opened.file ? (
          <PdfPage
            file={opened.file}
            pageNumber={pageNumber}
            pageCount={pageCount}
            size={size}
            zoom={zoom}
            boxes={boxes}
            fileName={document.filename}
            issueTitle={selected?.title ?? null}
            onFailed={onRenderFailed}
          />
        ) : (
          <div
            className={classes.page}
            style={{ width: `${zoom}%`, aspectRatio: `${size.width} / ${size.height}` }}
            role="status"
            aria-label="Loading the page"
          >
            <Skeleton height="100%" radius={0} />
          </div>
        )}
      </div>
    </section>
  );
}
