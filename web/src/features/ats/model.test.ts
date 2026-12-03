import { describe, expect, it } from "vitest";

import {
  buildLineRows,
  compareSections,
  comparisonRows,
  countBySeverity,
  countLineMarks,
  describeGrounding,
  describeLocation,
  exportState,
  findingLineRange,
  formatDate,
  formatLineRange,
  groupFindings,
  groupSuggestions,
  measuredEntries,
  measurementRows,
  parseLineRange,
  pendingSuggestions,
  preselectJob,
  unsupportedItemsFromMessage,
} from "./model";
import {
  makeExportFile,
  makeFinding,
  makeJob,
  makeLine,
  makeMeasurements,
  makeRevisionSummary,
  makeSections,
  makeSuggestion,
  twoColumnLines,
} from "./testing";

describe("findings", () => {
  it("separates parseability from tailoring and orders each group by severity", () => {
    const groups = groupFindings([
      makeFinding({ key: "a", severity: "cosmetic" }),
      makeFinding({ key: "t", kind: "tailoring", severity: "may_lose_information" }),
      makeFinding({ key: "b", severity: "blocks_parsing" }),
      makeFinding({ key: "c", severity: "may_lose_information" }),
    ]);
    expect(groups.parseability.map((finding) => finding.key)).toEqual(["b", "c", "a"]);
    expect(groups.tailoring.map((finding) => finding.key)).toEqual(["t"]);
  });

  it("counts findings per severity and nothing else", () => {
    const counts = countBySeverity([
      makeFinding(),
      makeFinding({ severity: "cosmetic" }),
      makeFinding({ severity: "cosmetic" }),
    ]);
    expect(counts).toEqual({ blocks_parsing: 1, may_lose_information: 0, cosmetic: 2 });
  });

  it("describes a location with 1-based line numbers", () => {
    expect(
      describeLocation({ page: 1, line_start: 4, line_end: 7, region: "body", section: null }),
    ).toBe("Page 1, lines 5–8");
    expect(describeLocation({ page: 1, line_start: 23, line_end: 23, section: "experience" })).toBe(
      "Page 1, line 24, employment section",
    );
    expect(describeLocation({ page: 2, line_start: 6, line_end: 19, region: "table" })).toBe(
      "Page 2, lines 7–20, table",
    );
    expect(describeLocation({})).toBeNull();
  });

  it("gives the line range of a finding, or null when it has no lines", () => {
    expect(findingLineRange({ line_start: 4, line_end: 7 })).toEqual({ start: 4, end: 7 });
    expect(findingLineRange({ line_start: 9, line_end: null })).toEqual({ start: 9, end: 9 });
    expect(findingLineRange({ page: 1 })).toBeNull();
    expect(findingLineRange(undefined)).toBeNull();
  });

  it("round-trips a line range through the address and ignores anything else", () => {
    expect(parseLineRange(formatLineRange({ start: 4, end: 7 }))).toEqual({ start: 4, end: 7 });
    expect(parseLineRange("7-4")).toEqual({ start: 4, end: 7 });
    expect(parseLineRange("4")).toBeNull();
    expect(parseLineRange("a-b")).toBeNull();
    expect(parseLineRange("<script>")).toBeNull();
    expect(parseLineRange(null)).toBeNull();
  });

  it("labels the numbers behind a finding", () => {
    expect(measuredEntries({ column_switches: 11, gutters: [196.5], odd_key: "x" })).toEqual([
      {
        key: "column_switches",
        label: "Adjacent lines that come from different columns",
        value: "11",
      },
      { key: "gutters", label: "Gutters", value: "196.5" },
      { key: "odd_key", label: "Odd key", value: "x" },
    ]);
    expect(measuredEntries(undefined)).toEqual([]);
  });

  it("lists every measurement with a label and names the sections", () => {
    const rows = measurementRows(makeMeasurements({ core_sections_missing: ["education"] }));
    const byKey = Object.fromEntries(rows.map((row) => [row.key, row]));
    expect(byKey.column_switches).toMatchObject({
      label: "Adjacent lines that come from different columns",
      value: "11",
    });
    expect(byKey.core_sections_missing?.value).toBe("Education");
    expect(byKey.core_sections_detected?.value).toBe("Contact, Skills, Employment, Education");
    expect(rows.every((row) => row.label.length > 0)).toBe(true);
  });
});

describe("line highlighting model", () => {
  it("marks exactly the lines the API counts as column changes (11 for the sample CV)", () => {
    const rows = buildLineRows(twoColumnLines(), "parser");
    expect(rows).toHaveLength(44);
    expect(countLineMarks(rows).columnJumps).toBe(makeMeasurements().column_switches);
    expect(rows.filter((row) => row.columnJump).map((row) => row.parserNumber)).toEqual([
      6, 7, 21, 23, 24, 25, 27, 32, 33, 37, 40,
    ]);
  });

  it("does not compare header and footer lines, lines without a column, or two pages", () => {
    const rows = buildLineRows(
      [
        makeLine(0, { column: 1, region: "header" }),
        makeLine(1, { column: 0 }),
        makeLine(2, { column: null }),
        makeLine(3, { column: 0 }),
        makeLine(4, { column: 1, page: 2 }),
        makeLine(5, { column: 0, page: 2 }),
      ],
      "parser",
    );
    expect(rows.map((row) => row.columnJump)).toEqual([false, false, false, false, false, true]);
    expect(rows.map((row) => row.startsPage)).toEqual([true, false, false, false, true, false]);
  });

  it("marks lines that join two columns or are not returned by a simple parser", () => {
    const rows = buildLineRows(
      [
        makeLine(0, { mixed_columns: true }),
        makeLine(1, { survives_simple_parse: false, region: "textbox" }),
        makeLine(2),
      ],
      "parser",
    );
    expect(countLineMarks(rows)).toEqual({
      columnJumps: 0,
      mixedColumns: 1,
      lostInSimpleParse: 1,
      outsideBody: 1,
    });
  });

  it("highlights a finding's lines by their parser position in both orders", () => {
    const lines = twoColumnLines();
    const parser = buildLineRows(lines, "parser", { start: 4, end: 7 });
    expect(parser.filter((row) => row.highlighted).map((row) => row.index)).toEqual([4, 5, 6, 7]);

    const page = buildLineRows(lines, "page", { start: 4, end: 7 });
    expect(
      page
        .filter((row) => row.highlighted)
        .map((row) => row.index)
        .sort(),
    ).toEqual([4, 5, 6, 7]);
    // In the page's order the same lines are no longer next to each other.
    const positions = page.filter((row) => row.highlighted).map((row) => row.pageNumber);
    expect(Math.max(...positions) - Math.min(...positions)).toBeGreaterThan(3);
  });

  it("shows the page's order without column-change marks and keeps both numbers", () => {
    const rows = buildLineRows(twoColumnLines(), "page");
    expect(rows.map((row) => row.pageNumber)).toEqual(rows.map((_, position) => position + 1));
    expect(rows.some((row) => row.columnJump)).toBe(false);
    expect(rows.at(-1)).toMatchObject({ index: 2, parserNumber: 3, region: "footer" });
  });
});

describe("sections", () => {
  it("lists the four core sections first and says where the two readings differ", () => {
    const rows = compareSections(makeSections("parser"), makeSections("intended"));
    expect(rows.slice(0, 4).map((row) => row.kind)).toEqual([
      "contact",
      "experience",
      "education",
      "skills",
    ]);
    const skills = rows.find((row) => row.kind === "skills");
    expect(skills).toMatchObject({ differs: true, parser: { lines: 1 }, page: { lines: 5 } });
    const experience = rows.find((row) => row.kind === "experience");
    expect(experience).toMatchObject({
      differs: false,
      parser: { nonstandard: true, headings: ["Where I've Worked"] },
    });
    expect(rows.find((row) => row.kind === "summary")?.core).toBe(false);
  });

  it("reports a core section the parser did not find", () => {
    const parser = makeSections("parser");
    parser.sections = (parser.sections ?? []).filter((span) => span.kind !== "education");
    const education = compareSections(parser, makeSections("intended")).find(
      (row) => row.kind === "education",
    );
    expect(education).toMatchObject({ differs: true, parser: { found: false, lines: 0 } });
  });
});

describe("edits", () => {
  it("groups edits into parseability, own wording and tailoring", () => {
    const groups = groupSuggestions([
      makeSuggestion({ id: 1 }),
      makeSuggestion({ id: 5, category: "tailoring", kind: "wording", source: "user" }),
      makeSuggestion({ id: 6, category: "tailoring", kind: "tailoring", source: "user_confirmed" }),
    ]);
    expect(groups.parseability.map((s) => s.id)).toEqual([1]);
    expect(groups.ownWording.map((s) => s.id)).toEqual([5]);
    expect(groups.tailoring.map((s) => s.id)).toEqual([6]);
  });

  it("counts only undecided edits as pending", () => {
    expect(
      pendingSuggestions([
        makeSuggestion({ id: 1, status: "accepted" }),
        makeSuggestion({ id: 2 }),
        makeSuggestion({ id: 3, status: "rejected" }),
      ]).map((s) => s.id),
    ).toEqual([2]);
  });

  it("describes the fact check: nothing new, new words, unsupported items", () => {
    expect(describeGrounding({ status: "grounded" })).toMatchObject({ tone: "green" });
    expect(describeGrounding({ status: "flagged", new_words: ["robust"] })).toMatchObject({
      tone: "amber",
      newWords: ["robust"],
    });
    expect(describeGrounding({ status: "rejected", unsupported: ["97"] })).toMatchObject({
      tone: "red",
      unsupported: ["97"],
    });
  });

  it("reads the refused items out of the API's 422 message", () => {
    const message =
      "Not in your CV or your confirmed facts: '97', '$2M', 'Kubernetes'. A reworded line may not add figures, dates, names or skills. If this is real experience, add it to your confirmed facts first.";
    expect(unsupportedItemsFromMessage(message)).toEqual(["97", "$2M", "Kubernetes"]);
    expect(
      unsupportedItemsFromMessage(
        "Not in your CV or your confirmed facts: 'O'Brien Ltd.'. A reworded line may not add figures.",
      ),
    ).toEqual(["O'Brien Ltd."]);
    expect(unsupportedItemsFromMessage("This is the same as the current text.")).toEqual([]);
    expect(unsupportedItemsFromMessage(undefined)).toEqual([]);
  });
});

describe("approval and export state", () => {
  const original = makeRevisionSummary({ id: 1, number: 1, is_head: false });

  it("has nothing to approve when the file has no text", () => {
    expect(exportState([])).toMatchObject({
      stage: "no_revision",
      toApprove: null,
      toExport: null,
      primary: null,
    });
  });

  it("asks for approval first and offers no export", () => {
    const head = makeRevisionSummary({ id: 2, number: 2, kind: "derived", is_head: true });
    const state = exportState([original, head]);
    expect(state).toMatchObject({ stage: "needs_approval", primary: "approve", toExport: null });
    expect(state.toApprove?.id).toBe(2);
    expect(state.original?.id).toBe(1);
  });

  it("offers export once the current revision is approved", () => {
    const head = makeRevisionSummary({
      id: 2,
      number: 2,
      kind: "derived",
      is_head: true,
      approved: true,
    });
    const state = exportState([original, head]);
    expect(state).toMatchObject({ stage: "approved_current", primary: "export", toApprove: null });
    expect(state.toExport?.id).toBe(2);
  });

  it("knows when the approved revision was exported", () => {
    const head = makeRevisionSummary({
      id: 2,
      number: 2,
      kind: "derived",
      is_head: true,
      approved: true,
      exported: ["docx", "pdf"],
    });
    expect(exportState([original, head])).toMatchObject({
      stage: "exported_current",
      hasExport: true,
      primary: null,
    });
  });

  it("says the approved revision is older after a later edit, and export means that one", () => {
    const approved = makeRevisionSummary({
      id: 2,
      number: 2,
      kind: "derived",
      is_head: false,
      approved: true,
      exported: ["docx", "pdf"],
    });
    const head = makeRevisionSummary({ id: 3, number: 3, kind: "derived", is_head: true });
    const state = exportState([original, approved, head], {
      approved_revision_id: 2,
      head_revision_id: 3,
    });
    expect(state.stage).toBe("approved_older");
    expect(state.primary).toBe("approve");
    expect(state.toApprove?.number).toBe(3);
    expect(state.toExport?.number).toBe(2);
    expect(state.hasExport).toBe(true);
  });

  it("uses the newest approved revision when several were approved", () => {
    const first = makeRevisionSummary({ id: 2, number: 2, is_head: false, approved: true });
    const second = makeRevisionSummary({ id: 3, number: 3, is_head: false, approved: true });
    const head = makeRevisionSummary({ id: 4, number: 4, is_head: true });
    expect(exportState([original, first, second, head]).approved?.number).toBe(3);
  });
});

describe("verification comparison", () => {
  it("puts both files' before and after values in one row and leaves all-zero rows out", () => {
    const files = [makeExportFile("docx"), makeExportFile("pdf")];
    const rows = comparisonRows(files);
    expect(rows.map((row) => row.key)).toEqual(["columns", "column_switches", "misfiled_lines"]);
    expect(rows.find((row) => row.key === "column_switches")).toMatchObject({
      before: 11,
      after: { docx: 0, pdf: 0 },
      unchanged: false,
    });
    expect(comparisonRows(files, { includeZero: true }).map((row) => row.key)).toContain(
      "text_box_lines",
    );
  });

  it("keeps a per-file difference visible", () => {
    const pdf = makeExportFile("pdf", {
      comparison: [{ key: "images", label: "Pictures", before: 1, after: 1 }],
    });
    const docx = makeExportFile("docx", {
      comparison: [{ key: "images", label: "Pictures", before: 1, after: 0 }],
    });
    expect(comparisonRows([docx, pdf])).toEqual([
      { key: "images", label: "Pictures", before: 1, after: { docx: 0, pdf: 1 }, unchanged: false },
    ]);
  });
});

describe("job preselection", () => {
  const jobs = [makeJob({ id: 3, listing_id: 12 }), makeJob({ id: 4, title: "Analyst" })];

  it("finds a board job by its id or by the listing it was saved from", () => {
    expect(preselectJob(jobs, { job: "4" })).toMatchObject({ status: "resolved", job: { id: 4 } });
    expect(preselectJob(jobs, { listing: "12" })).toMatchObject({
      status: "resolved",
      job: { id: 3 },
    });
    expect(preselectJob(jobs, { listing: "12", job: "99" })).toMatchObject({
      status: "resolved",
      job: { id: 3 },
    });
  });

  it("says when the role is not on the board", () => {
    expect(preselectJob(jobs, { listing: "77" })).toEqual({
      status: "unresolved",
      reason: "listing",
    });
    expect(preselectJob(jobs, { job: "77" })).toEqual({ status: "unresolved", reason: "job" });
    expect(preselectJob(jobs, { job: "1 OR 1=1" })).toEqual({
      status: "unresolved",
      reason: "job",
    });
    expect(preselectJob(jobs, {})).toEqual({ status: "none" });
  });
});

describe("dates", () => {
  it("formats API dates for people", () => {
    expect(formatDate("2026-12-01")).toBe("1 Dec 2026");
    expect(formatDate("2026-12-02T07:21:08Z")).toMatch(/2 Dec 2026/);
    expect(formatDate(null)).toBe("");
    expect(formatDate("soon")).toBe("soon");
  });
});
