import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { ExportPanel, VerificationReport } from "./ExportPanel";
import {
  makeDocument,
  makeExportFile,
  makeExportReport,
  makeJob,
  makeReview,
  makeRevision,
  makeRevisionSummary,
  makeSuggestion,
  renderAts,
  serveApi,
} from "./testing";
import type { CvReview, CvRevisionSummary } from "./types";

const original = makeRevisionSummary({ id: 1, number: 1, is_head: false });
const derived = (overrides: Partial<CvRevisionSummary>) =>
  makeRevisionSummary({ id: 5, number: 5, kind: "derived", is_head: true, ...overrides });

function renderPanel(revisions: CvRevisionSummary[], review: CvReview = makeReview()) {
  const onOpenEdits = vi.fn();
  renderAts(<ExportPanel review={review} revisions={revisions} onOpenEdits={onOpenEdits} />);
  return { onOpenEdits };
}

describe("ExportPanel: approve, then export", () => {
  it("offers approval only, and no export, while nothing is approved", () => {
    serveApi({ "GET /api/v1/jobs": () => [] });
    renderPanel([original, derived({})]);
    expect(screen.getByTestId("ats-approval-status")).toHaveAttribute(
      "data-stage",
      "needs_approval",
    );
    expect(screen.getByTestId("ats-approval-status")).toHaveTextContent(
      "Revision 5 is not approved yet",
    );
    expect(screen.getByRole("button", { name: "Approve revision 5" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /Export/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("ats-export-unavailable")).toHaveTextContent(
      "Export is available after you approve a revision.",
    );
    expect(screen.queryByTestId("ats-verification-report")).not.toBeInTheDocument();
    // Undecided edits are pointed out, not hidden.
    expect(screen.getByTestId("ats-approval-status")).toHaveTextContent(
      "2 proposed edits are still undecided",
    );
  });

  it("approves exactly the current revision", async () => {
    const calls = serveApi({
      "GET /api/v1/jobs": () => [],
      "POST /api/v1/ats/revisions/{revision_id}/approve": () =>
        makeRevision({ id: 5, number: 5, approved: true }),
    });
    renderPanel([original, derived({})]);
    await userEvent.click(screen.getByRole("button", { name: "Approve revision 5" }));
    await waitFor(() =>
      expect(calls.filter((call) => call.method === "POST")).toEqual([
        expect.objectContaining({
          path: "/api/v1/ats/revisions/{revision_id}/approve",
          pathParams: { revision_id: 5 },
        }),
      ]),
    );
  });

  it("exports the approved current revision and shows the measured result", async () => {
    const calls = serveApi({
      "GET /api/v1/jobs": () => [],
      "POST /api/v1/ats/revisions/{revision_id}/exports": () => makeExportReport(),
    });
    renderPanel([original, derived({ approved: true, approved_at: "2026-12-02T09:00:00Z" })]);
    expect(screen.getByTestId("ats-approval-status")).toHaveAttribute(
      "data-stage",
      "approved_current",
    );
    expect(screen.queryByRole("button", { name: /Approve revision/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Export approved revision 5" }));

    const report = await screen.findByTestId("ats-verification-report");
    expect(report).toHaveAttribute("data-passed", "true");
    expect(within(report).getByRole("heading", { level: 2 })).toHaveTextContent(
      "Verification report for revision 5",
    );
    expect(calls.find((call) => call.method === "POST")).toMatchObject({
      pathParams: { revision_id: 5 },
    });
  });

  it("loads the stored report of an exported revision after a reload", async () => {
    const calls = serveApi({
      "GET /api/v1/jobs": () => [],
      "GET /api/v1/ats/revisions/{revision_id}/exports": () => makeExportReport(),
    });
    renderPanel([original, derived({ approved: true, exported: ["docx", "pdf"] })]);
    expect(await screen.findByTestId("ats-verification-report")).toBeInTheDocument();
    expect(screen.getByTestId("ats-approval-status")).toHaveAttribute(
      "data-stage",
      "exported_current",
    );
    expect(screen.getByRole("button", { name: "Export again: approved revision 5" })).toBeEnabled();
    expect(calls.filter((call) => call.path.endsWith("/exports"))).toHaveLength(1);
  });

  it("does not ask for a report that cannot exist (no 404 for an unexported revision)", () => {
    const calls = serveApi({ "GET /api/v1/jobs": () => [] });
    renderPanel([original, derived({ approved: true })]);
    expect(calls.some((call) => call.path.endsWith("/exports"))).toBe(false);
  });

  it("says the approved revision is older after a later edit and what export then means", () => {
    serveApi({
      "GET /api/v1/jobs": () => [],
      "GET /api/v1/ats/revisions/{revision_id}/exports": () => makeExportReport({ revision_id: 5 }),
    });
    const approved = derived({ is_head: false, approved: true, exported: ["docx", "pdf"] });
    const head = makeRevisionSummary({ id: 6, number: 6, kind: "derived", is_head: true });
    renderPanel(
      [original, approved, head],
      makeReview({ document: makeDocument({ approved_revision_id: 5, head_revision_id: 6 }) }),
    );
    const status = screen.getByTestId("ats-approval-status");
    expect(status).toHaveAttribute("data-stage", "approved_older");
    expect(status).toHaveTextContent("The approved revision is older than your latest edits");
    expect(status).toHaveTextContent(
      "the current revision is 6 and is not approved. An export is made from the approved revision 5",
    );
    expect(screen.getByRole("button", { name: "Approve revision 6" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Export again: approved revision 5" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /revision 6$/ })).toBe(
      screen.getByRole("button", { name: "Approve revision 6" }),
    );
  });

  it("handles the API's 409 when the revision is not approved after all", async () => {
    serveApi({
      "GET /api/v1/jobs": () => [],
      "POST /api/v1/ats/revisions/{revision_id}/exports": () => {
        throw apiError(409, {
          code: "revision_not_approved",
          message:
            "Approve this revision first. Only a revision you reviewed and approved is exported.",
        });
      },
    });
    renderPanel([original, derived({ approved: true })]);
    await userEvent.click(screen.getByRole("button", { name: "Export approved revision 5" }));
    const notice = await screen.findByTestId("ats-export-not-approved");
    expect(notice).toHaveTextContent("This revision is not approved");
    expect(notice).toHaveTextContent("Approve this revision first.");
    expect(screen.queryByTestId("ats-verification-report")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("links the approved revision to a board job and shows the link", async () => {
    const calls = serveApi({
      "GET /api/v1/jobs": () => [
        makeJob({ id: 3 }),
        makeJob({ id: 4, title: "Analyst", company: "Acme" }),
      ],
      "POST /api/v1/ats/revisions/{revision_id}/link": () => ({
        job_id: 4,
        job_title: "Analyst",
        job_company: "Acme",
        cv_revision_id: 5,
        document_id: 1,
        revision_approved: true,
      }),
    });
    renderPanel([original, derived({ approved: true, linked_job_ids: [3] })]);
    const linked = await screen.findByTestId("ats-linked-jobs");
    expect(linked).toHaveTextContent(
      "Linked Senior Data Engineer — Fjordbyte GmbH uses revision 5",
    );

    await userEvent.selectOptions(screen.getByLabelText("Job to link"), "4");
    await userEvent.click(screen.getByRole("button", { name: "Link revision 5 to this job" }));
    await waitFor(() =>
      expect(calls.find((call) => call.path.endsWith("/link"))).toMatchObject({
        pathParams: { revision_id: 5 },
        body: { job_id: 4 },
      }),
    );
  });

  it("offers no link before a revision is approved", () => {
    serveApi({ "GET /api/v1/jobs": () => [makeJob()] });
    renderPanel([original, derived({})]);
    expect(screen.queryByRole("heading", { name: "Link to a job on your board" })).toBeNull();
  });

  it("has one primary button per state", () => {
    serveApi({ "GET /api/v1/jobs": () => [] });
    renderPanel([original, derived({})], makeReview({ suggestions: [makeSuggestion()] }));
    const filled = [...document.querySelectorAll("button")].filter(
      (button) => button.getAttribute("data-variant") === "filled",
    );
    expect(filled.map((button) => button.textContent)).toEqual(["Approve revision 5"]);
  });
});

describe("VerificationReport", () => {
  it("shows per file: reading order, approved facts n of n, findings that block parsing", () => {
    renderAts(<VerificationReport report={makeExportReport()} revisionNumber={5} />);
    for (const type of ["DOCX", "PDF"]) {
      const card = screen.getByRole("article", { name: `${type} file` });
      expect(card.querySelector('[data-check="order"]')).toHaveTextContent(
        "Preserved: 33 of 33 lines found in order",
      );
      expect(card.querySelector('[data-check="facts"]')).toHaveTextContent("36 of 36 found");
      expect(card.querySelector('[data-check="blocking"]')).toHaveTextContent(
        "0 findings in this file (1 in your upload)",
      );
      expect(within(card).getByText("Checks passed")).toBeInTheDocument();
      expect(card).toHaveTextContent(`Mira_Solberg_CV.${type.toLowerCase()}`);
    }
    expect(screen.getByText("Both files passed the re-read")).toBeInTheDocument();
  });

  it("renders the before → after measurements as one compact table", async () => {
    renderAts(<VerificationReport report={makeExportReport()} revisionNumber={5} />);
    const table = screen.getByTestId("ats-comparison");
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Measurement", "Before (upload)", "After (DOCX)", "After (PDF)"]);
    expect(
      within(table).getByRole("row", {
        name: "Adjacent lines that come from different columns 11 0 0",
      }),
    ).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: "Text columns 2 1 1" })).toBeInTheDocument();
    // Rows that are 0 before and after are left out until asked for.
    expect(within(table).queryByRole("row", { name: /Lines inside text boxes/ })).toBeNull();
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Also show measurements that are 0 before and after" }),
    );
    expect(
      within(table).getByRole("row", { name: "Lines inside text boxes 0 0 0" }),
    ).toBeInTheDocument();
  });

  it("lists edits that were not applied and findings that remain", () => {
    const remaining = makeReview().findings[1]!;
    const report = makeExportReport({
      not_applied: ["Rename the heading to 'Work Experience'"],
      files: [
        makeExportFile("docx", { remaining_findings: [remaining] }),
        makeExportFile("pdf", { remaining_findings: [remaining] }),
      ],
    });
    renderAts(<VerificationReport report={report} revisionNumber={5} />);
    expect(
      within(screen.getByRole("list", { name: "Edits not applied" })).getAllByRole("listitem"),
    ).toHaveLength(1);
    expect(screen.getByTestId("ats-not-applied")).toHaveTextContent(
      "Rename the heading to 'Work Experience'",
    );
    expect(
      within(screen.getByRole("list", { name: "Findings that remain in the export" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["1 picture in the file"]);
  });

  it("reports a failed check honestly: order lost and a fact missing", () => {
    const report = makeExportReport({
      passed: false,
      files: [
        makeExportFile("docx"),
        makeExportFile("pdf", {
          passed: false,
          order_matches: false,
          lines_in_order: 30,
          first_line_out_of_order: "Senior Data Engineer",
          facts_found: 35,
          missing_facts: [{ kind: "figure", value: "42%", found: false }],
        }),
      ],
    });
    renderAts(<VerificationReport report={report} revisionNumber={5} />);
    expect(screen.getByTestId("ats-verification-report")).toHaveAttribute("data-passed", "false");
    const pdf = screen.getByRole("article", { name: "PDF file" });
    expect(pdf).toHaveAttribute("data-passed", "false");
    expect(pdf.querySelector('[data-check="order"]')).toHaveTextContent(
      "Not preserved: 30 of 33 lines found in order. First line out of order: “Senior Data Engineer”",
    );
    expect(pdf.querySelector('[data-check="facts"]')).toHaveTextContent("35 of 36 found");
    expect(
      within(pdf).getByRole("list", { name: "Facts missing from the PDF file" }),
    ).toHaveTextContent("42%");
    expect(screen.getAllByText("A check failed").length).toBeGreaterThanOrEqual(2);
  });

  it("downloads a file under the exact name the API gave", async () => {
    const onDownload = vi.fn();
    renderAts(
      <VerificationReport report={makeExportReport()} revisionNumber={5} onDownload={onDownload} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Download Mira_Solberg_CV.pdf" }));
    expect(onDownload).toHaveBeenCalledWith(
      expect.objectContaining({ file_type: "pdf", file_name: "Mira_Solberg_CV.pdf" }),
    );
    expect(screen.getByRole("button", { name: "Download Mira_Solberg_CV.docx" })).toBeEnabled();
  });
});
