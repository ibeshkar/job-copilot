// What: builders for API objects and a small fake of the API client, for the ATS tests.
// Why: every test names only what it is about; the rest is a realistic default taken from
//      the API's answer for the two-column sample CV (same numbers, shortened text).

import type { ReactElement } from "react";
import { vi } from "vitest";

import { UserContext } from "@/hooks/useSession";
import { api } from "@/lib/api";
import { apiError, okResult } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import type {
  AtsRubric,
  CvDocument,
  CvExportFile,
  CvExportReport,
  CvExportVerification,
  CvFinding,
  CvLine,
  CvMeasurements,
  CvReview,
  CvRevision,
  CvRevisionSummary,
  CvSectionReport,
  CvSuggestion,
  CvTailoring,
  JobCard,
} from "./types";

export const DISCLAIMER =
  "These are measurements of this file, not a prediction. Applicant tracking systems use " +
  "different parsers and none of them publishes its exact rules, so there is no universal " +
  "'ATS score', and a clean result does not guarantee an interview.";

export function makeLine(index: number, overrides: Partial<CvLine> = {}): CvLine {
  return {
    index,
    text: `line ${index}`,
    page: 1,
    region: "body",
    column: 0,
    intended_index: index,
    mixed_columns: false,
    survives_simple_parse: true,
    located: true,
    bold: false,
    heading_style: false,
    ...overrides,
  };
}

/**
 * The column of every line of the two-column sample CV, in the parser's order: three
 * header/footer lines, then a sidebar (0) and a main column (1) stored row by row.
 * The API measures 11 column changes in 40 adjacent pairs for it.
 */
export const TWO_COLUMN_PATTERN: readonly (number | null)[] = [
  null,
  null,
  null,
  0,
  0,
  1,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  0,
  1,
  1,
  0,
  1,
  0,
  0,
  1,
  1,
  1,
  1,
  1,
  0,
  1,
  1,
  1,
  1,
  0,
  0,
  0,
  1,
  1,
  1,
  1,
  1,
];

export function twoColumnLines(): CvLine[] {
  // Page order: header lines, the whole sidebar, the whole main column, the footer line.
  const body = TWO_COLUMN_PATTERN.map((column, index) => ({ column, index })).filter(
    (entry) => entry.column !== null,
  );
  const pageOrder = [
    0,
    1,
    ...body.filter((entry) => entry.column === 0).map((entry) => entry.index),
    ...body.filter((entry) => entry.column === 1).map((entry) => entry.index),
    2,
  ];
  return TWO_COLUMN_PATTERN.map((column, index) =>
    makeLine(index, {
      column,
      region:
        index < 2
          ? "header"
          : index === 2
            ? "footer"
            : index >= 6 && index <= 19
              ? "table"
              : "body",
      intended_index: pageOrder.indexOf(index),
      text:
        index === 0
          ? "mira.solberg@example.com | +49 30 5550142"
          : index === 4
            ? "Skills"
            : index === 5
              ? "Profile"
              : `line ${index}`,
    }),
  );
}

export function makeMeasurements(overrides: Partial<CvMeasurements> = {}): CvMeasurements {
  return {
    text_chars: 849,
    lines: 44,
    columns: 2,
    column_line_pairs: 40,
    column_switches: 11,
    expected_column_switches: 1,
    mixed_column_lines: 0,
    order_pairs: 40,
    out_of_order_pairs: 11,
    misfiled_lines: 20,
    tables: 1,
    table_lines: 14,
    text_boxes: 0,
    text_box_lines: 0,
    header_footer_lines: 3,
    contact_items: 3,
    contact_only_in_header_footer: 3,
    lines_not_in_main_text: 0,
    lines_outside_body_paragraphs: 0,
    images: 1,
    image_only_pages: 0,
    section_columns: 1,
    core_sections_detected: ["contact", "skills", "experience", "education"],
    core_sections_missing: [],
    nonstandard_headings: 1,
    unrecognised_headings: 0,
    encoding_issues: 0,
    letter_spaced_lines: 0,
    small_text_chars: 0,
    unlocated_lines: 0,
    ...overrides,
  };
}

export function makeFinding(overrides: Partial<CvFinding> = {}): CvFinding {
  return {
    key: "reading_order",
    rubric_id: "reading_order",
    kind: "parseability",
    severity: "blocks_parsing",
    title: "The stored text order mixes the columns",
    location: { page: 1, line_start: 4, line_end: 7, region: "body", section: null },
    excerpt: "Skills / Profile / Skill / Level",
    evidence:
      "In this file's stored text order, lines from different columns are adjacent in 11 of 40 line pairs; reading each column once from top to bottom needs 1.",
    measured: { column_switches: 11, column_line_pairs: 40, expected_column_switches: 1 },
    impact:
      "A parser that follows the stored order reads the sidebar and the main column as one mixed list.",
    fix: "Read the columns one after the other, so the export holds every line once.",
    fix_kind: "suggestion",
    confidence: "medium",
    uncertainty: "Columns are detected from empty vertical strips on the page, a heuristic.",
    ...overrides,
  };
}

export function makeSuggestion(overrides: Partial<CvSuggestion> = {}): CvSuggestion {
  return {
    id: 1,
    document_id: 1,
    key: "reading_order",
    rubric_id: "reading_order",
    category: "parseability",
    kind: "layout",
    source: "deterministic",
    title: "Read the columns one after the other",
    reason: "Puts every line in the order it appears on the page.",
    original_text: "Skills\nProfile\nSkill",
    proposed_text: "Skills\nSkill\nProfile",
    finding_key: "reading_order",
    grounding: { status: "grounded", unsupported: [], new_words: [] },
    status: "pending",
    decided_at: null,
    ...overrides,
  };
}

export function makeRubric(): AtsRubric {
  return {
    disclaimer: DISCLAIMER,
    checks: [
      {
        id: "reading_order",
        kind: "parseability",
        title: "Reading order",
        measures: "The order of lines in the file's stored text compared with the page.",
        impact:
          "When text from two places is mixed, a parser files entries under the wrong heading.",
        fix: "Use one column.",
        note: "Parsers that detect columns may read the file correctly.",
        sources: [
          {
            source_id: "textkernel",
            vendor: "Textkernel",
            title: "Improving Information Extraction from Column Resumes",
            url: "https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes",
            accessed: "2026-12-01",
            statement:
              "A basic rendering of a column layout mixes information from different sections.",
          },
        ],
      },
      {
        id: "job_keywords",
        kind: "tailoring",
        title: "Skills named in a job posting",
        measures: "Listed skill terms in a posting you saved that are absent from the CV.",
        impact: "A recruiter searching for the term does not find the CV.",
        fix: "Confirm real experience.",
        note: "",
        sources: [],
      },
    ],
    sources: [
      {
        id: "textkernel",
        vendor: "Textkernel",
        title: "Improving Information Extraction from Column Resumes",
        url: "https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes",
        accessed: "2026-12-01",
        page_updated: null,
        note: "Engineering article by a parser vendor.",
      },
    ],
  };
}

export function makeDocument(overrides: Partial<CvDocument> = {}): CvDocument {
  return {
    id: 1,
    filename: "two_column_header_table.pdf",
    file_type: "pdf",
    size_bytes: 42477,
    status: "ok",
    data_origin: "upload",
    page_count: 1,
    created_at: "2026-12-02T07:21:08Z",
    original_revision_id: 1,
    head_revision_id: 1,
    approved_revision_id: null,
    findings_blocking: 1,
    findings_may_lose_information: 4,
    findings_cosmetic: 1,
    suggestions_pending: 4,
    ...overrides,
  };
}

export function makeRevisionSummary(overrides: Partial<CvRevisionSummary> = {}): CvRevisionSummary {
  return {
    id: 1,
    document_id: 1,
    number: 1,
    kind: "original",
    parent_id: null,
    change_note: "As uploaded, in the order a simple parser reads the file.",
    suggestion_id: null,
    is_head: true,
    approved: false,
    approved_at: null,
    created_at: "2026-12-02T07:21:08Z",
    linked_job_ids: [],
    exported: [],
    ...overrides,
  };
}

export function makeRevision(overrides: Partial<CvRevision> = {}): CvRevision {
  return {
    ...makeRevisionSummary(),
    content: {
      blocks: [
        { id: "b1", kind: "name", text: "Mira Solberg", intended_rank: 0, region: "body" },
        {
          id: "b2",
          kind: "bullet",
          text: "- Cut nightly pipeline runtime by 42% by moving 180 Airflow jobs to incremental loads.",
          intended_rank: 1,
          region: "body",
        },
      ] as CvRevision["content"]["blocks"],
      sections: [],
      contact: {},
    },
    text: "Mira Solberg\n- Cut nightly pipeline runtime by 42% by moving 180 Airflow jobs to incremental loads.",
    contact: { name: "Mira Solberg" },
    sections: [],
    ...overrides,
  };
}

export function makeSections(order: "parser" | "intended"): CvSectionReport {
  const parser = order === "parser";
  return {
    order,
    sections: [
      {
        kind: "contact",
        heading: null,
        heading_standard: true,
        start: 0,
        end: 3,
        line_indexes: [0, 1, 2, 3],
      },
      {
        kind: "skills",
        heading: "Skills",
        heading_standard: true,
        start: 4,
        end: 4,
        line_indexes: parser ? [4] : [4, 6, 7, 8, 9],
      },
      {
        kind: "summary",
        heading: "Profile",
        heading_standard: true,
        start: 5,
        end: 21,
        line_indexes: parser ? [5, 6, 7, 8, 9, 20, 21] : [5, 20, 21],
      },
      {
        kind: "experience",
        heading: "Where I've Worked",
        heading_standard: false,
        start: 23,
        end: 30,
        line_indexes: [23, 26, 27],
      },
      {
        kind: "education",
        heading: "Education",
        heading_standard: true,
        start: 39,
        end: 43,
        line_indexes: [39, 40],
      },
    ],
    contact: {
      name: "Mira Solberg",
      emails: ["mira.solberg@example.com"],
      phones: ["+49 30 5550142"],
      links: [],
      location: "Berlin, Germany",
    },
    contact_items: [
      {
        kind: "email",
        value: "mira.solberg@example.com",
        line_indexes: [0],
        regions: ["header"],
        only_in_header_footer: true,
      },
    ],
    detected: ["contact", "skills", "summary", "experience", "education"],
    missing_core: [],
    nonstandard_headings: [],
    unrecognised_headings: [],
  };
}

export function makeReview(overrides: Partial<CvReview> = {}): CvReview {
  const lines = twoColumnLines();
  return {
    document: makeDocument(),
    disclaimer: DISCLAIMER,
    insufficient_text: null,
    reading_order: lines,
    intended_order: [...lines].sort((a, b) => a.intended_index - b.intended_index),
    pages: [],
    tables: [],
    sections_parser: makeSections("parser"),
    sections_intended: makeSections("intended"),
    measurements: makeMeasurements(),
    findings: [
      makeFinding(),
      makeFinding({
        key: "graphics",
        rubric_id: "graphics",
        severity: "cosmetic",
        title: "1 picture in the file",
        location: { page: 1 },
        excerpt: "",
        evidence: "1 picture found.",
        impact: "Words that are part of a picture are not read.",
        fix: "Keep facts as text.",
        fix_kind: "export",
        confidence: "high",
        uncertainty: "This review cannot see what a picture shows.",
        measured: { images: 1 },
      }),
    ],
    suggestions: [
      makeSuggestion(),
      makeSuggestion({
        id: 4,
        key: "heading:b23",
        kind: "wording",
        title: "Rename the heading to 'Work Experience'",
        reason: "Only the heading changes.",
        original_text: "Where I've Worked",
        proposed_text: "Work Experience",
      }),
    ],
    rubric: makeRubric(),
    original_revision: makeRevision(),
    head_revision: makeRevision(),
    ...overrides,
  };
}

export function makeVerification(
  fileType: "pdf" | "docx",
  overrides: Partial<CvExportVerification> = {},
): CvExportVerification {
  return {
    file_type: fileType,
    size_bytes: 40000,
    sha256: fileType === "pdf" ? "51654197a2" : "85291df27c",
    text_status: "ok",
    lines_total: 33,
    lines_in_order: 33,
    first_line_out_of_order: null,
    extra_chars: 0,
    order_matches: true,
    facts_total: 36,
    facts_found: 36,
    missing_facts: [],
    blocking_findings: [],
    remaining_findings: [],
    core_sections_missing: [],
    measurements: makeMeasurements({ columns: 1, column_switches: 0, misfiled_lines: 0 }),
    comparison: [
      { key: "columns", label: "Text columns", before: 2, after: 1 },
      {
        key: "column_switches",
        label: "Adjacent lines that come from different columns",
        before: 11,
        after: 0,
      },
      {
        key: "misfiled_lines",
        label: "Lines read under a different section heading than on the page",
        before: 20,
        after: 0,
      },
      { key: "text_box_lines", label: "Lines inside text boxes", before: 0, after: 0 },
    ],
    blocking_before: 1,
    blocking_after: 0,
    passed: true,
    ...overrides,
  };
}

export function makeExportFile(
  fileType: "pdf" | "docx",
  verification: Partial<CvExportVerification> = {},
): CvExportFile {
  return {
    file_type: fileType,
    file_name: `Mira_Solberg_CV.${fileType}`,
    size_bytes: 40000,
    sha256: fileType === "pdf" ? "51654197a2" : "85291df27c",
    download_path: `/api/v1/ats/revisions/5/exports/${fileType}`,
    verification: makeVerification(fileType, verification),
  };
}

export function makeExportReport(overrides: Partial<CvExportReport> = {}): CvExportReport {
  return {
    revision_id: 5,
    document_id: 1,
    passed: true,
    files: [makeExportFile("docx"), makeExportFile("pdf")],
    not_applied: [],
    summary:
      "Re-read both exported files. DOCX: 33 of 33 lines in order, 36 of 36 approved facts found.",
    created_at: "2026-12-02T07:21:51Z",
    ...overrides,
  };
}

export function makeJob(overrides: Partial<JobCard> = {}): JobCard {
  return {
    id: 3,
    title: "Senior Data Engineer",
    company: "Fjordbyte GmbH",
    company_known: true,
    notes: "",
    stage: "not_started",
    status: "saved",
    status_source: "manual",
    waiting_for_you: false,
    listing_id: null,
    work_mode: "unknown",
    ...overrides,
  };
}

export function makeTailoring(overrides: Partial<CvTailoring> = {}): CvTailoring {
  return {
    document_id: 1,
    job_id: 3,
    job_title: "Senior Data Engineer",
    job_company: "Fjordbyte GmbH",
    terms_source: "posting_text",
    terms_found: ["Python", "Kubernetes"],
    in_cv: ["Python"],
    confirmed_earlier: [],
    questions: [
      {
        id: 1,
        document_id: 1,
        job_id: 3,
        term: "Kubernetes",
        question:
          "The posting names Kubernetes; your CV does not. Do you have experience with Kubernetes?",
        status: "open",
        suggestion_id: null,
        answered_at: null,
      },
    ],
    note: "Compared a fixed list of skill terms.",
    ...overrides,
  };
}

// ---------------------------------------------------------------- fake API

export interface ApiCall {
  method: "GET" | "POST" | "DELETE";
  path: string;
  body?: unknown;
  pathParams?: Record<string, unknown>;
}

type Init = { body?: unknown; params?: { path?: Record<string, unknown> } };
type Handler = (call: ApiCall) => unknown;

/**
 * Routes the shared client by "METHOD /templated/path". A handler returns the answer's data
 * or throws an `ApiError`; a path without a handler answers 404.
 */
export function serveApi(routes: Record<string, Handler>): ApiCall[] {
  const calls: ApiCall[] = [];
  const answer = (method: ApiCall["method"]) => async (path: string, init?: Init) => {
    const call: ApiCall = { method, path, body: init?.body, pathParams: init?.params?.path };
    calls.push(call);
    const handler = routes[`${method} ${path}`];
    if (!handler) throw apiError(404);
    return okResult(await handler(call), method === "POST" ? 201 : 200);
  };
  for (const method of ["GET", "POST", "DELETE"] as const) {
    (
      vi.spyOn(api, method) as unknown as { mockImplementation: (fn: unknown) => void }
    ).mockImplementation(answer(method));
  }
  return calls;
}

/** Renders inside the app's providers with a signed-in user (for `useUser()`). */
export function renderAts(ui: ReactElement) {
  return renderWithProviders(
    <UserContext.Provider value={{ id: 7, email: "ada@example.com", display_name: "Ada" }}>
      {ui}
    </UserContext.Provider>,
  );
}
