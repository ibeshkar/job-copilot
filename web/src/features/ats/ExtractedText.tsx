// What: the "What survived parsing" view: every line of the CV in the order a simple parser
//       stores it, next to (or instead of) the order the page shows; the sections and the
//       contact details as the parser sees them.
// Why: "the columns are mixed" means nothing until the user sees their own lines out of
//      order. Lines that jump between columns, join two columns or are not returned by a
//      plain-text reader are marked with a label and an icon, and a finding's location is
//      highlighted and scrolled into view.
// Note: CV text is rendered as plain text only (<UntrustedText>), never as HTML, and the
//       links inside it are not made clickable.

"use client";

import { Button, SegmentedControl, Title, VisuallyHidden } from "@mantine/core";
import { IconArrowsSplit2, IconEyeOff, IconGitMerge } from "@tabler/icons-react";
import { useEffect, useMemo, useRef, type ReactNode } from "react";

import { UntrustedText } from "@/components";

import classes from "./ats.module.css";
import {
  REGION_LABEL,
  SECTION_LABEL,
  buildLineRows,
  compareSections,
  countLineMarks,
  isMarked,
  plural,
  type LineOrder,
  type LineRange,
  type LineRow,
  type SectionSide,
} from "./model";
import { ToneBadge } from "./ToneBadge";
import type { CvLine, CvReview, CvSectionReport } from "./types";

export type TextView = LineOrder | "both";

export const TEXT_VIEWS: readonly TextView[] = ["parser", "page", "both"];

const PANE_TITLE: Record<LineOrder, { title: string; hint: string }> = {
  parser: {
    title: "As a simple parser reads it",
    hint: "The order the file stores the text in.",
  },
  page: {
    title: "As laid out on the page",
    hint: "Each column read once, top to bottom.",
  },
};

interface LinePaneProps {
  lines: readonly CvLine[];
  order: LineOrder;
  highlight: LineRange | null;
  showColumns: boolean;
  /** Scroll to and focus the first highlighted line (only one pane does). */
  focusHighlight: boolean;
}

function LineFlags({ row, order }: { row: LineRow; order: LineOrder }) {
  return (
    <>
      {row.columnJump ? (
        <span className={classes.lineFlag}>
          <IconArrowsSplit2 size={12} aria-hidden="true" />
          Jumps from another column
        </span>
      ) : null}
      {row.mixedColumns ? (
        <span className={classes.lineFlag}>
          <IconGitMerge size={12} aria-hidden="true" />
          Joins text from two columns
        </span>
      ) : null}
      {row.lostInSimpleParse ? (
        <span className={classes.lineFlag}>
          <IconEyeOff size={12} aria-hidden="true" />
          Not returned by a simple parser
        </span>
      ) : null}
      {order === "page" && row.parserNumber !== row.pageNumber ? (
        <span>read as line {row.parserNumber}</span>
      ) : null}
    </>
  );
}

function LinePane({ lines, order, highlight, showColumns, focusHighlight }: LinePaneProps) {
  const rows = useMemo(() => buildLineRows(lines, order, highlight), [lines, order, highlight]);
  const firstHighlighted = useRef<HTMLLIElement | null>(null);
  const firstIndex = rows.find((row) => row.highlighted)?.index ?? null;
  const highlightKey = highlight ? `${highlight.start}-${highlight.end}` : "";

  useEffect(() => {
    if (!focusHighlight || !highlightKey) return;
    const element = firstHighlighted.current;
    if (!element) return;
    element.scrollIntoView({ block: "center" });
    element.focus({ preventScroll: true });
  }, [focusHighlight, highlightKey, order]);

  const titleId = `ats-lines-${order}`;
  return (
    <section className={classes.pane} aria-labelledby={titleId} data-testid={`ats-pane-${order}`}>
      <Title order={3} size="h5" id={titleId} className={classes.paneTitle}>
        {PANE_TITLE[order].title}
        <span className={classes.paneHint}>{PANE_TITLE[order].hint}</span>
      </Title>
      <ol className={classes.lines}>
        {rows.flatMap((row) => {
          const marked = isMarked(row);
          const items = [];
          if (row.startsPage) {
            items.push(
              <li key={`page-${row.index}`} className={classes.pageMark}>
                Page {row.page}
              </li>,
            );
          }
          items.push(
            <li
              key={row.index}
              className={classes.line}
              data-line={row.index}
              data-marked={marked ? "true" : undefined}
              data-column-jump={row.columnJump ? "true" : undefined}
              data-highlighted={row.highlighted ? "true" : undefined}
              ref={row.index === firstIndex ? firstHighlighted : undefined}
              tabIndex={row.index === firstIndex ? -1 : undefined}
            >
              <span className={classes.lineNumber}>
                <VisuallyHidden>Line </VisuallyHidden>
                {order === "parser" ? row.parserNumber : row.pageNumber}
              </span>
              <span className={classes.lineBody}>
                <UntrustedText
                  as="div"
                  text={row.text}
                  className={classes.lineText}
                  fallback={<span className={classes.muted}>(empty line)</span>}
                />
                <span className={classes.lineMeta}>
                  {row.highlighted ? (
                    <span className={classes.lineFlagShown}>Location of the finding</span>
                  ) : null}
                  {row.region !== "body" ? <span>{REGION_LABEL[row.region]}</span> : null}
                  {showColumns && row.column !== null ? <span>Column {row.column + 1}</span> : null}
                  <LineFlags row={row} order={order} />
                </span>
              </span>
            </li>,
          );
          return items;
        })}
      </ol>
    </section>
  );
}

function SectionCell({ side }: { side: SectionSide }) {
  if (!side.found) return <span className={classes.muted}>Not detected</span>;
  return (
    <>
      {side.headings.length > 0 ? (
        side.headings.map((heading, index) => (
          <span key={`${heading}-${index}`}>
            {index > 0 ? ", " : null}
            <UntrustedText as="span" text={`“${heading}”`} preserveLineBreaks={false} />
          </span>
        ))
      ) : (
        <span className={classes.muted}>No heading (the lines before the first one)</span>
      )}
      <span className={classes.sourceMeta}>
        {plural(side.lines, "line")}
        {side.nonstandard ? " · unusual heading" : ""}
      </span>
    </>
  );
}

export interface SectionsTableProps {
  parser: CvSectionReport;
  page: CvSectionReport;
}

export function SectionsTable({ parser, page }: SectionsTableProps) {
  const rows = compareSections(parser, page);
  return (
    <div className={classes.tableWrap}>
      <table className={classes.table} data-testid="ats-sections">
        <caption>
          Which lines end up under which heading: in the parser&apos;s order and in the page&apos;s
          order.
        </caption>
        <thead>
          <tr>
            <th scope="col">Section</th>
            <th scope="col">As a simple parser reads it</th>
            <th scope="col">As laid out on the page</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.kind} data-differs={row.differs ? "true" : undefined}>
              <th scope="row">
                {row.label}
                {row.differs ? (
                  <span className={classes.sourceMeta}>
                    <ToneBadge tone="amber">Read differently</ToneBadge>
                  </span>
                ) : null}
              </th>
              <td>
                <SectionCell side={row.parser} />
              </td>
              <td>
                <SectionCell side={row.page} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function regionsText(regions: readonly CvLine["region"][]): string {
  return [...new Set(regions)].map((region) => REGION_LABEL[region].toLowerCase()).join(", ");
}

export function ContactDetails({ report }: { report: CvSectionReport }) {
  const contact = report.contact ?? {};
  const items = report.contact_items ?? [];
  const kindLabel = { email: "E-mail", phone: "Phone", link: "Link" } as const;
  const nothing = !contact.name && !contact.location && items.length === 0;
  if (nothing) {
    return <p className={classes.note}>No contact details were detected in the extracted text.</p>;
  }
  return (
    <dl className={classes.facts} data-testid="ats-contact">
      <dt>Name</dt>
      <dd>
        <UntrustedText
          as="span"
          text={contact.name}
          preserveLineBreaks={false}
          fallback={<span className={classes.muted}>Not detected</span>}
        />
      </dd>
      {items.map((item) => (
        <FragmentRow key={`${item.kind}-${item.value}`} label={kindLabel[item.kind]}>
          <UntrustedText as="span" text={item.value} preserveLineBreaks={false} />{" "}
          <span className={classes.muted}>(found in the {regionsText(item.regions)})</span>{" "}
          {item.only_in_header_footer ? (
            <ToneBadge tone="amber">Only in a header or footer</ToneBadge>
          ) : null}
        </FragmentRow>
      ))}
      <dt>Location</dt>
      <dd>
        <UntrustedText
          as="span"
          text={contact.location}
          preserveLineBreaks={false}
          fallback={<span className={classes.muted}>Not detected</span>}
        />
      </dd>
    </dl>
  );
}

function FragmentRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  );
}

export interface ExtractedTextProps {
  review: CvReview;
  view: TextView;
  onViewChange: (view: TextView) => void;
  /** The lines of a finding to highlight, in parser-order positions. */
  highlight: LineRange | null;
  onClearHighlight: () => void;
}

export function ExtractedText({
  review,
  view,
  onViewChange,
  highlight,
  onClearHighlight,
}: ExtractedTextProps) {
  const lines = review.reading_order;
  const marks = useMemo(() => countLineMarks(buildLineRows(lines, "parser")), [lines]);
  const showColumns =
    review.measurements.columns > 1 || lines.some((line) => (line.column ?? 0) > 0);
  const orders: LineOrder[] = view === "both" ? ["parser", "page"] : [view];
  const missing = review.sections_parser.missing_core ?? [];
  const unrecognised = review.sections_parser.unrecognised_headings ?? [];

  return (
    <div className={classes.stack}>
      <section className={classes.section} aria-labelledby="ats-text-title">
        <Title order={2} size="h3" id="ats-text-title" className={classes.sectionTitle}>
          The extracted text
        </Title>
        <p className={classes.lead}>
          {plural(lines.length, "line")} were read from your file. The first view is the order the
          file stores them in — what a parser that does not look at the layout gets. Compare it with
          the order you see on the page.
        </p>
        <ul className={classes.legend} data-testid="ats-line-marks">
          <li>
            <span className={classes.lineFlag}>
              <IconArrowsSplit2 size={12} aria-hidden="true" />
              {plural(marks.columnJumps, "line")}
            </span>{" "}
            {marks.columnJumps === 1 ? "jumps" : "jump"} from another column
          </li>
          <li>
            <span className={classes.lineFlag}>
              <IconGitMerge size={12} aria-hidden="true" />
              {plural(marks.mixedColumns, "line")}
            </span>{" "}
            {marks.mixedColumns === 1 ? "joins" : "join"} text from two columns
          </li>
          <li>
            <span className={classes.lineFlag}>
              <IconEyeOff size={12} aria-hidden="true" />
              {plural(marks.lostInSimpleParse, "line")}
            </span>{" "}
            not returned by a simple parser
          </li>
          <li>{plural(marks.outsideBody, "line")} in a header, footer, table or text box</li>
        </ul>
        <div className={classes.textToolbar}>
          <SegmentedControl
            aria-label="Order of the lines"
            value={view}
            onChange={(value) => onViewChange(value as TextView)}
            data={[
              { value: "parser", label: "Parser order" },
              { value: "page", label: "Page order" },
              { value: "both", label: "Side by side" },
            ]}
          />
          {highlight ? (
            <p className={classes.statusLine} role="status">
              Showing the location of a finding:{" "}
              {highlight.start === highlight.end
                ? `line ${highlight.start + 1}`
                : `lines ${highlight.start + 1}–${highlight.end + 1}`}{" "}
              in the parser&apos;s order.{" "}
              <Button variant="subtle" size="compact-sm" onClick={onClearHighlight}>
                Clear highlight
              </Button>
            </p>
          ) : null}
        </div>
        <div className={classes.panes} data-panes={orders.length}>
          {orders.map((order, position) => (
            <LinePane
              key={order}
              lines={order === "parser" ? lines : review.intended_order}
              order={order}
              highlight={highlight}
              showColumns={showColumns}
              focusHighlight={position === 0}
            />
          ))}
        </div>
      </section>

      <section className={classes.section} aria-labelledby="ats-sections-title">
        <Title order={2} size="h3" id="ats-sections-title" className={classes.sectionTitle}>
          Detected sections
        </Title>
        <p className={classes.lead}>
          {missing.length === 0
            ? "The parser's reading contains all four core sections: contact, employment, education and skills."
            : `Not detected in the parser's reading: ${missing
                .map((kind) => SECTION_LABEL[kind].toLowerCase())
                .join(", ")}.`}{" "}
          Where the two readings differ, lines are filed under the wrong heading.
        </p>
        <SectionsTable parser={review.sections_parser} page={review.sections_intended} />
        {unrecognised.length > 0 ? (
          <div>
            <p className={classes.note}>Lines that look like headings but were not recognised:</p>
            <ul className={classes.chips}>
              {unrecognised.map((heading) => (
                <li key={heading.line_index} className={classes.chip}>
                  <UntrustedText as="span" text={heading.text} preserveLineBreaks={false} />{" "}
                  <span className={classes.muted}>(line {heading.line_index + 1})</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <section className={classes.section} aria-labelledby="ats-contact-title">
        <Title order={2} size="h3" id="ats-contact-title" className={classes.sectionTitle}>
          Detected contact details
        </Title>
        <ContactDetails report={review.sections_parser} />
      </section>
    </div>
  );
}
