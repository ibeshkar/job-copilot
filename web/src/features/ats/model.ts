// What: the logic of the "ATS CV review" screen without any React: how findings are grouped,
//       which extracted lines are marked, how edits are grouped, and which step of
//       approve → export the document is in.
// Why: these rules decide what the user is told about their CV. Keeping them as plain
//      functions makes each one testable against the API's own numbers.
// Rule: nothing here computes a score, a percentage or a prediction. The screen reports the
//       API's measurements and counts lines — nothing else.

import type {
  AtsRubric,
  AtsRubricCheck,
  Confidence,
  CvDocument,
  CvExportFile,
  CvFinding,
  CvFindingLocation,
  CvLine,
  CvMeasurements,
  CvRevisionSummary,
  CvSectionReport,
  CvSuggestion,
  FileType,
  FixKind,
  JobCard,
  Region,
  SectionKind,
  Severity,
} from "./types";

// ---------------------------------------------------------------- vocabulary

export type Tone = "neutral" | "blue" | "green" | "red" | "amber";

export const SEVERITY: Record<Severity, { label: string; tone: Tone; description: string }> = {
  blocks_parsing: {
    label: "Blocks parsing",
    tone: "red",
    description: "A parser that follows the stored text is likely to misread the file.",
  },
  may_lose_information: {
    label: "May lose information",
    tone: "amber",
    description: "Some parsers may drop or misfile this part.",
  },
  cosmetic: {
    label: "Cosmetic",
    tone: "neutral",
    description: "Unlikely to change what is read.",
  },
};

const SEVERITY_RANK: Record<Severity, number> = {
  blocks_parsing: 0,
  may_lose_information: 1,
  cosmetic: 2,
};

export const CONFIDENCE_LABEL: Record<Confidence, string> = {
  high: "High confidence",
  medium: "Medium confidence",
  low: "Low confidence",
};

export const FIX_KIND_LABEL: Record<FixKind, string> = {
  suggestion: "Fixed by accepting an edit",
  export: "Fixed by the single-column export",
  manual: "Needs a new file from you",
};

export const REGION_LABEL: Record<Region, string> = {
  body: "Body",
  header: "Page header",
  footer: "Page footer",
  table: "Table",
  textbox: "Text box",
};

export const SECTION_LABEL: Record<SectionKind, string> = {
  contact: "Contact",
  summary: "Summary",
  experience: "Employment",
  education: "Education",
  skills: "Skills",
  languages: "Languages",
  certifications: "Certifications",
  projects: "Projects",
  other: "Other",
};

/** The four sections the brief asks to show, in this order. */
export const CORE_SECTIONS: readonly SectionKind[] = [
  "contact",
  "experience",
  "education",
  "skills",
];

export const FILE_TYPE_LABEL: Record<FileType, string> = { pdf: "PDF", docx: "DOCX" };

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

// ---------------------------------------------------------------- findings

export interface FindingGroups {
  /** Can a parser read this file? */
  parseability: CvFinding[];
  /** Optional, about one specific job. */
  tailoring: CvFinding[];
}

/** Splits findings into the two labelled groups, each ordered by severity. */
export function groupFindings(findings: readonly CvFinding[]): FindingGroups {
  const bySeverity = (a: CvFinding, b: CvFinding): number =>
    SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity];
  return {
    parseability: findings.filter((finding) => finding.kind === "parseability").sort(bySeverity),
    tailoring: findings.filter((finding) => finding.kind === "tailoring").sort(bySeverity),
  };
}

export function countBySeverity(findings: readonly CvFinding[]): Record<Severity, number> {
  const counts: Record<Severity, number> = {
    blocks_parsing: 0,
    may_lose_information: 0,
    cosmetic: 0,
  };
  for (const finding of findings) counts[finding.severity] += 1;
  return counts;
}

/** An inclusive range of `CvLine.index` values (positions in the parser's reading order). */
export interface LineRange {
  start: number;
  end: number;
}

/** The lines a finding points at, or null when it is about the whole page or file. */
export function findingLineRange(location: CvFindingLocation | undefined): LineRange | null {
  const start = location?.line_start;
  if (start === null || start === undefined) return null;
  const end = location?.line_end ?? start;
  return { start: Math.min(start, end), end: Math.max(start, end) };
}

/** "Page 1, lines 5–8, table". Line numbers are 1-based, as the text view shows them. */
export function describeLocation(location: CvFindingLocation | undefined): string | null {
  if (!location) return null;
  const parts: string[] = [];
  if (typeof location.page === "number") parts.push(`Page ${location.page}`);
  const range = findingLineRange(location);
  if (range) {
    parts.push(
      range.start === range.end
        ? `line ${range.start + 1}`
        : `lines ${range.start + 1}–${range.end + 1}`,
    );
  }
  if (location.region && location.region !== "body") {
    parts.push(REGION_LABEL[location.region].toLowerCase());
  }
  if (location.section) parts.push(`${SECTION_LABEL[location.section].toLowerCase()} section`);
  return parts.length > 0 ? parts.join(", ") : null;
}

/** `?lines=4-7` ⇄ a range. Anything that is not two whole numbers is ignored. */
export function formatLineRange(range: LineRange): string {
  return `${range.start}-${range.end}`;
}

export function parseLineRange(value: string | null | undefined): LineRange | null {
  const match = /^(\d{1,6})-(\d{1,6})$/.exec(value ?? "");
  if (!match) return null;
  const start = Number(match[1]);
  const end = Number(match[2]);
  return { start: Math.min(start, end), end: Math.max(start, end) };
}

export function rubricCheckFor(
  rubric: AtsRubric | undefined,
  rubricId: string,
): AtsRubricCheck | null {
  return rubric?.checks.find((check) => check.id === rubricId) ?? null;
}

function humanizeKey(key: string): string {
  const words = key.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function formatMeasuredValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => formatMeasuredValue(item)).join(", ");
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : String(Math.round(value * 1000) / 1000);
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (value === null || value === undefined) return "–";
  return typeof value === "string" ? value : JSON.stringify(value);
}

export interface MeasuredEntry {
  key: string;
  label: string;
  value: string;
}

/** The numbers behind one finding (`CvFinding.measured`) as label/value rows. */
export function measuredEntries(measured: CvFinding["measured"]): MeasuredEntry[] {
  return Object.entries(measured ?? {}).map(([key, value]) => ({
    key,
    label: MEASUREMENT_LABELS[key] ?? humanizeKey(key),
    value: formatMeasuredValue(value),
  }));
}

// ---------------------------------------------------------------- measurements

/** The wording for each measurement. The compared ones match the API's export report. */
export const MEASUREMENT_LABELS: Record<string, string> = {
  text_chars: "Characters of text",
  lines: "Lines of text",
  columns: "Text columns",
  column_line_pairs: "Adjacent line pairs inside columns",
  column_switches: "Adjacent lines that come from different columns",
  expected_column_switches: "Column changes needed when each column is read once",
  mixed_column_lines: "Lines joining text from two columns",
  order_pairs: "Adjacent line pairs in the stored order",
  out_of_order_pairs: "Adjacent lines stored in a different order than on the page",
  misfiled_lines: "Lines read under a different section heading than on the page",
  tables: "Tables",
  table_lines: "Lines inside tables",
  text_boxes: "Text boxes",
  text_box_lines: "Lines inside text boxes",
  header_footer_lines: "Lines in the page header or footer",
  contact_items: "Contact details found",
  contact_only_in_header_footer: "Contact details found only in a header or footer",
  lines_not_in_main_text: "Lines stored outside the main text",
  lines_outside_body_paragraphs: "Lines outside the normal paragraphs (Word)",
  images: "Pictures",
  image_only_pages: "Pages that are only a picture",
  section_columns: "Word page column setting",
  core_sections_detected: "Core sections detected",
  core_sections_missing: "Core sections missing",
  nonstandard_headings: "Unusual section headings",
  unrecognised_headings: "Headings that were not recognised",
  encoding_issues: "Characters that may not extract correctly",
  letter_spaced_lines: "Letter-spaced lines",
  small_text_chars: "Characters smaller than 6 pt",
  unlocated_lines: "Lines without a page position",
};

const MEASUREMENT_ORDER = Object.keys(MEASUREMENT_LABELS);

export interface MeasurementRow {
  key: string;
  label: string;
  value: string;
}

/** Every measurement of the uploaded file as a table row, in a fixed order. */
export function measurementRows(measurements: CvMeasurements): MeasurementRow[] {
  const values = measurements as unknown as Record<string, unknown>;
  const keys = [
    ...MEASUREMENT_ORDER.filter((key) => key in values),
    ...Object.keys(values).filter((key) => !MEASUREMENT_ORDER.includes(key)),
  ];
  return keys.map((key) => {
    const value = values[key];
    const sections =
      Array.isArray(value) && (key === "core_sections_detected" || key === "core_sections_missing");
    return {
      key,
      label: MEASUREMENT_LABELS[key] ?? humanizeKey(key),
      value: sections
        ? (value as SectionKind[]).map((kind) => SECTION_LABEL[kind] ?? kind).join(", ") || "none"
        : formatMeasuredValue(value),
    };
  });
}

// ---------------------------------------------------------------- extracted text

export type LineOrder = "parser" | "page";

export interface LineRow {
  /** `CvLine.index`: the position in the parser's reading order (0-based). */
  index: number;
  /** The number shown in the parser-order view (1-based). */
  parserNumber: number;
  /** The position on the page, column-aware (1-based). */
  pageNumber: number;
  text: string;
  page: number | null;
  region: Region;
  /** 0 = leftmost column; null = spans the page or unknown. */
  column: number | null;
  /** True when this row starts a new page in the order shown. */
  startsPage: boolean;
  /** Parser order only: the previous column line on this page sits in another column. */
  columnJump: boolean;
  /** One stored line joins text from two columns. */
  mixedColumns: boolean;
  /** A plain-text reader does not return this line (e.g. a Word header or text box). */
  lostInSimpleParse: boolean;
  /** Inside the range the user asked to see (a finding's location). */
  highlighted: boolean;
}

/**
 * The lines to show, in the parser's order or the page's order, with the marks.
 *
 * `columnJump` follows the API's own rule for "adjacent lines that come from different
 * columns" (app/ats/checks.py): only lines that sit in a column are compared, header and
 * footer lines are skipped, and a pair must be on the same page. The number of marked rows
 * therefore equals `measurements.column_switches`.
 */
export function buildLineRows(
  lines: readonly CvLine[],
  order: LineOrder,
  highlight: LineRange | null = null,
): LineRow[] {
  const sorted = [...lines].sort((a, b) =>
    order === "parser" ? a.index - b.index : a.intended_index - b.intended_index,
  );
  let previousColumnLine: CvLine | null = null;
  let previousPage: number | null | undefined;
  return sorted.map((line) => {
    const page = line.page ?? null;
    let columnJump = false;
    const inColumn =
      line.column !== null &&
      line.column !== undefined &&
      line.region !== "header" &&
      line.region !== "footer";
    if (inColumn) {
      if (order === "parser" && previousColumnLine !== null) {
        columnJump =
          (previousColumnLine.page ?? null) === page && previousColumnLine.column !== line.column;
      }
      previousColumnLine = line;
    }
    const startsPage = page !== null && page !== previousPage;
    previousPage = page;
    return {
      index: line.index,
      parserNumber: line.index + 1,
      pageNumber: line.intended_index + 1,
      text: line.text,
      page,
      region: line.region,
      column: line.column ?? null,
      startsPage,
      columnJump,
      mixedColumns: line.mixed_columns,
      lostInSimpleParse: !line.survives_simple_parse,
      highlighted:
        highlight !== null && line.index >= highlight.start && line.index <= highlight.end,
    };
  });
}

export interface LineMarkCounts {
  columnJumps: number;
  mixedColumns: number;
  lostInSimpleParse: number;
  outsideBody: number;
}

export function countLineMarks(rows: readonly LineRow[]): LineMarkCounts {
  return {
    columnJumps: rows.filter((row) => row.columnJump).length,
    mixedColumns: rows.filter((row) => row.mixedColumns).length,
    lostInSimpleParse: rows.filter((row) => row.lostInSimpleParse).length,
    outsideBody: rows.filter((row) => row.region !== "body").length,
  };
}

/** True when a line carries any mark a reader should notice. */
export function isMarked(row: LineRow): boolean {
  return row.columnJump || row.mixedColumns || row.lostInSimpleParse;
}

// ---------------------------------------------------------------- sections

export interface SectionSide {
  found: boolean;
  /** Heading texts as written in the file (may be empty for the lines before any heading). */
  headings: string[];
  lines: number;
  nonstandard: boolean;
}

export interface SectionRow {
  kind: SectionKind;
  label: string;
  core: boolean;
  parser: SectionSide;
  page: SectionSide;
  /** The parser files a different number of lines under this section than the page shows. */
  differs: boolean;
}

function sectionSide(report: CvSectionReport, kind: SectionKind): SectionSide {
  const spans = (report.sections ?? []).filter((span) => span.kind === kind);
  return {
    found: spans.length > 0,
    headings: spans.flatMap((span) => (span.heading ? [span.heading] : [])),
    lines: spans.reduce((total, span) => total + (span.line_indexes ?? []).length, 0),
    nonstandard: spans.some((span) => !span.heading_standard),
  };
}

/** Core sections first (always listed), then every other section either reading found. */
export function compareSections(parser: CvSectionReport, page: CvSectionReport): SectionRow[] {
  const seen = new Set<SectionKind>(CORE_SECTIONS);
  const others: SectionKind[] = [];
  for (const span of [...(parser.sections ?? []), ...(page.sections ?? [])]) {
    if (!seen.has(span.kind)) {
      seen.add(span.kind);
      others.push(span.kind);
    }
  }
  return [...CORE_SECTIONS, ...others].map((kind) => {
    const parserSide = sectionSide(parser, kind);
    const pageSide = sectionSide(page, kind);
    return {
      kind,
      label: SECTION_LABEL[kind],
      core: CORE_SECTIONS.includes(kind),
      parser: parserSide,
      page: pageSide,
      differs: parserSide.found !== pageSide.found || parserSide.lines !== pageSide.lines,
    };
  });
}

// ---------------------------------------------------------------- suggested edits

export interface SuggestionGroups {
  /** Layout and heading edits computed from the file. */
  parseability: CvSuggestion[];
  /** The user's own wording for a line. */
  ownWording: CvSuggestion[];
  /** "Add this skill" edits created by a "yes" to a tailoring question. */
  tailoring: CvSuggestion[];
}

export function groupSuggestions(suggestions: readonly CvSuggestion[]): SuggestionGroups {
  const groups: SuggestionGroups = { parseability: [], ownWording: [], tailoring: [] };
  for (const suggestion of suggestions) {
    if (suggestion.category === "parseability") groups.parseability.push(suggestion);
    else if (suggestion.kind === "tailoring" || suggestion.source === "user_confirmed") {
      groups.tailoring.push(suggestion);
    } else groups.ownWording.push(suggestion);
  }
  return groups;
}

export function pendingSuggestions(suggestions: readonly CvSuggestion[]): CvSuggestion[] {
  return suggestions.filter((suggestion) => suggestion.status === "pending");
}

export const SUGGESTION_SOURCE_LABEL: Record<CvSuggestion["source"], string> = {
  deterministic: "Computed from your file. Your own words, moved or tidied.",
  ai: "Written by a model and fact-checked against your CV.",
  user: "Your own wording.",
  user_confirmed: "Built from an answer you gave.",
};

export interface GroundingSummary {
  tone: Tone;
  label: string;
  detail: string;
  unsupported: string[];
  newWords: string[];
}

/** What the fact check said about a proposed text, in words. */
export function describeGrounding(grounding: CvSuggestion["grounding"]): GroundingSummary {
  const unsupported = grounding.unsupported ?? [];
  const newWords = grounding.new_words ?? [];
  if (grounding.status === "rejected" || unsupported.length > 0) {
    return {
      tone: "red",
      label: "Fact check: not supported",
      detail: "These items are not in your CV or your confirmed facts.",
      unsupported,
      newWords,
    };
  }
  if (grounding.status === "flagged" || newWords.length > 0) {
    return {
      tone: "amber",
      label: "Fact check: new words",
      detail:
        "No new figure, date, name or skill. These ordinary words are not in your CV — check that they say what you mean.",
      unsupported,
      newWords,
    };
  }
  return {
    tone: "green",
    label: "Fact check: nothing new",
    detail: "Adds no figure, date, name or skill that is not already in your CV.",
    unsupported,
    newWords,
  };
}

/**
 * The items the API refused in a reworded line. The API reports them inside the message of
 * the 422 (`fields.text`: "Not in your CV or your confirmed facts: '97', '$2M'. A reworded
 * line …"); there is no separate list, so they are read from that sentence. An empty list
 * means the message has another form — the caller then shows the message as it is.
 */
export function unsupportedItemsFromMessage(message: string | undefined): string[] {
  const match = /^Not in your CV[^:]*:\s*(.+?)\.\s+A reworded line/s.exec(message ?? "");
  const listed = match?.[1];
  if (!listed) return [];
  return listed
    .split(/',\s*'/)
    .map((item) => item.replace(/^'/, "").replace(/'$/, "").trim())
    .filter(Boolean);
}

// ---------------------------------------------------------------- approve and export

export type ExportStage =
  /** The file has no text: there is no revision to approve. */
  | "no_revision"
  /** No revision is approved. */
  | "needs_approval"
  /** The current revision is approved and has not been exported. */
  | "approved_current"
  /** The current revision is approved and its files exist. */
  | "exported_current"
  /** An older revision is approved; the current one has later edits and is not approved. */
  | "approved_older";

export interface ExportState {
  stage: ExportStage;
  /** The current revision (original + accepted edits). */
  head: CvRevisionSummary | null;
  /** The newest approved revision: the only one an export is offered for. */
  approved: CvRevisionSummary | null;
  original: CvRevisionSummary | null;
  /** The revision the "Approve" button would approve, or null when nothing needs approval. */
  toApprove: CvRevisionSummary | null;
  /** The revision the "Export" button would export, or null when export is not offered. */
  toExport: CvRevisionSummary | null;
  /** True when the approved revision already has exported files (a report can be loaded). */
  hasExport: boolean;
  /** The one filled button of the "Approve & export" view. */
  primary: "approve" | "export" | null;
}

/**
 * Where the document stands between "edited" and "exported".
 *
 * Export is offered only for an approved revision. Any edit after an approval makes a new,
 * unapproved current revision: then the approved one is older, export still means that older
 * revision, and approving the current one is the primary step.
 */
export function exportState(
  revisions: readonly CvRevisionSummary[],
  document: Pick<CvDocument, "approved_revision_id" | "head_revision_id"> | null = null,
): ExportState {
  const original = revisions.find((revision) => revision.kind === "original") ?? null;
  const head =
    revisions.find((revision) => revision.is_head) ??
    revisions.find((revision) => revision.id === document?.head_revision_id) ??
    null;
  const approvedRevisions = revisions.filter((revision) => revision.approved);
  const approved =
    (head?.approved ? head : null) ??
    approvedRevisions.find((revision) => revision.id === document?.approved_revision_id) ??
    approvedRevisions.reduce<CvRevisionSummary | null>(
      (newest, revision) =>
        newest === null || revision.number > newest.number ? revision : newest,
      null,
    );
  const hasExport = (approved?.exported ?? []).length > 0;

  if (head === null) {
    return {
      stage: "no_revision",
      head,
      approved: null,
      original,
      toApprove: null,
      toExport: null,
      hasExport: false,
      primary: null,
    };
  }
  if (approved === null) {
    return {
      stage: "needs_approval",
      head,
      approved,
      original,
      toApprove: head,
      toExport: null,
      hasExport: false,
      primary: "approve",
    };
  }
  if (approved.id !== head.id) {
    return {
      stage: "approved_older",
      head,
      approved,
      original,
      toApprove: head,
      toExport: approved,
      hasExport,
      primary: "approve",
    };
  }
  return {
    stage: hasExport ? "exported_current" : "approved_current",
    head,
    approved,
    original,
    toApprove: null,
    toExport: approved,
    hasExport,
    primary: hasExport ? null : "export",
  };
}

export interface ComparisonRow {
  key: string;
  label: string;
  before: number;
  /** After, per exported file type; null when that file has no such measurement. */
  after: Partial<Record<FileType, number>>;
  /** Every "after" value equals "before". */
  unchanged: boolean;
}

/**
 * The before → after measurements of all exported files in one table. "Before" is the
 * uploaded file and is the same for every export. Rows that are 0 before and 0 after in
 * every file say nothing and are left out unless `includeZero` is set.
 */
export function comparisonRows(
  files: readonly CvExportFile[],
  options: { includeZero?: boolean } = {},
): ComparisonRow[] {
  const rows = new Map<string, ComparisonRow>();
  for (const file of files) {
    for (const delta of file.verification.comparison ?? []) {
      const row = rows.get(delta.key) ?? {
        key: delta.key,
        label: delta.label,
        before: delta.before,
        after: {},
        unchanged: true,
      };
      row.after[file.file_type] = delta.after;
      if (delta.after !== delta.before) row.unchanged = false;
      rows.set(delta.key, row);
    }
  }
  const all = [...rows.values()];
  if (options.includeZero) return all;
  return all.filter(
    (row) => row.before !== 0 || Object.values(row.after).some((value) => value !== 0),
  );
}

// ---------------------------------------------------------------- jobs

export function jobLabel(job: Pick<JobCard, "title" | "company">): string {
  return job.company ? `${job.title} — ${job.company}` : job.title;
}

export type JobPreselection =
  | { status: "none" }
  | { status: "resolved"; job: JobCard }
  /** The page was opened for a role that is not on the board (yet). */
  | { status: "unresolved"; reason: "listing" | "job" };

function positiveInt(value: string | null | undefined): number | null {
  return /^\d{1,9}$/.test(value ?? "") ? Number(value) : null;
}

/**
 * Which board job the page was opened for. The Jobs page links here with `?listing=<id>` and,
 * once the role was saved, `&job=<id>`. A board card is found by its id, else by the listing
 * it was saved from. A listing that is not on the board cannot be tailored to.
 */
export function preselectJob(
  jobs: readonly JobCard[],
  params: { job?: string | null; listing?: string | null },
): JobPreselection {
  if (!params.job && !params.listing) return { status: "none" };
  const jobId = positiveInt(params.job);
  const listingId = positiveInt(params.listing);
  const job =
    (jobId === null ? undefined : jobs.find((candidate) => candidate.id === jobId)) ??
    (listingId === null ? undefined : jobs.find((candidate) => candidate.listing_id === listingId));
  if (job) return { status: "resolved", job };
  return { status: "unresolved", reason: params.listing ? "listing" : "job" };
}

// ---------------------------------------------------------------- dates

/** A date for people, e.g. "2 Dec 2026". The input is an ISO date or date-time. */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: /^\d{4}-\d{2}-\d{2}$/.test(value) ? "UTC" : undefined,
  }).format(date);
}

// ---------------------------------------------------------------- CV Studio: ATS review

export interface Readability {
  /** Parseability findings, most severe first. */
  issues: CvFinding[];
  /** Parseability checks of the rubric that produced no finding for this file. */
  passed: AtsRubricCheck[];
}

/**
 * "N checks passed | M issues": counts of rubric checks, never a score. A check passes when
 * it ran on this file and found nothing to report.
 */
export function readability(
  rubric: AtsRubric | undefined,
  findings: readonly CvFinding[],
): Readability {
  const issues = groupFindings(findings).parseability;
  const flagged = new Set(issues.map((finding) => finding.rubric_id));
  const passed = (rubric?.checks ?? []).filter(
    (check) => check.kind === "parseability" && !flagged.has(check.id),
  );
  return { issues, passed };
}

/** The first sentence of a text: the one-line impact on a collapsed issue. */
export function firstSentence(text: string): string {
  const match = /^(.+?[.!?])(\s|$)/s.exec(text.trim());
  return (match?.[1] ?? text).trim();
}

/** The edits proposed for one finding, in the order the server sent them. */
export function suggestionsFor(
  finding: Pick<CvFinding, "key">,
  suggestions: readonly CvSuggestion[],
): CvSuggestion[] {
  return suggestions.filter((suggestion) => suggestion.finding_key === finding.key);
}

/** A highlight rectangle in percent of the page, from a box in PDF points (top-left origin). */
export interface PageRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Extra room around the text so the highlight does not touch the letters (in points). */
const HIGHLIGHT_PAD_PT = 2;

export function pageRect(
  box: readonly number[],
  page: { width: number; height: number },
): PageRect | null {
  const [x0, y0, x1, y1] = box;
  if (
    x0 === undefined ||
    y0 === undefined ||
    x1 === undefined ||
    y1 === undefined ||
    !(page.width > 0 && page.height > 0) ||
    !(x1 > x0 && y1 > y0)
  ) {
    return null;
  }
  const clamp = (value: number, max: number): number => Math.min(Math.max(value, 0), max);
  const left = clamp(x0 - HIGHLIGHT_PAD_PT, page.width);
  const top = clamp(y0 - HIGHLIGHT_PAD_PT, page.height);
  const right = clamp(x1 + HIGHLIGHT_PAD_PT, page.width);
  const bottom = clamp(y1 + HIGHLIGHT_PAD_PT, page.height);
  return {
    left: (left / page.width) * 100,
    top: (top / page.height) * 100,
    width: ((right - left) / page.width) * 100,
    height: ((bottom - top) / page.height) * 100,
  };
}

export const ZOOM_STEPS = [50, 75, 100, 125, 150, 200] as const;
export type Zoom = (typeof ZOOM_STEPS)[number];

export function nextZoom(zoom: Zoom, direction: 1 | -1): Zoom {
  const index = ZOOM_STEPS.indexOf(zoom) + direction;
  return ZOOM_STEPS[Math.min(Math.max(index, 0), ZOOM_STEPS.length - 1)] ?? zoom;
}
