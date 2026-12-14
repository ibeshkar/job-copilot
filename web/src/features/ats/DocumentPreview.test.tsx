import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DocumentPreview } from "./DocumentPreview";
import { openPdf, type PdfFile } from "./pdf";
import { makeDocument, makeFinding, makeReview, renderAts, serveApi } from "./testing";
import type { CvFinding, CvReview } from "./types";

vi.mock("./pdf", () => ({ openPdf: vi.fn(), isCancelled: () => false }));

const A4 = { width: 595.3, height: 841.9 };

function pdfReview(): CvReview {
  return makeReview({
    document: makeDocument({ file_type: "pdf", filename: "Android_Engineer_CV.pdf" }),
    pages: [1, 2].map((number) => ({
      number,
      ...A4,
      text_chars: 900,
      columns: 1,
      gutters: [],
      images: 0,
      image_coverage: 0,
      image_only: false,
    })),
  });
}

const contact: CvFinding = makeFinding({
  key: "header_footer_contact",
  rubric_id: "header_footer_contact",
  severity: "may_lose_information",
  title: "Contact details are only in the page header or footer",
  page: 1,
  boxes: [
    [56.7, 26.9, 326.2, 35.9],
    [423.0, 26.9, 538.6, 35.9],
  ],
});

let file: PdfFile;

beforeEach(() => {
  file = { pageCount: 2, render: vi.fn(() => Promise.resolve()), destroy: vi.fn() };
  vi.mocked(openPdf).mockReset();
  vi.mocked(openPdf).mockResolvedValue(file);
});

function serveFile() {
  return serveApi({
    "GET /api/v1/ats/documents/{document_id}/file": () => new ArrayBuffer(8),
  });
}

describe("DocumentPreview: a PDF", () => {
  it("loads the uploaded file and shows the toolbar with labelled zoom and page buttons", async () => {
    const calls = serveFile();
    renderAts(<DocumentPreview review={pdfReview()} selected={null} />);
    const toolbar = screen.getByRole("toolbar", { name: "Page preview" });
    expect(within(toolbar).getByText("Android_Engineer_CV.pdf")).toBeVisible();
    expect(
      await screen.findByRole("img", { name: "Page 1 of 2 of Android_Engineer_CV.pdf" }),
    ).toBeInTheDocument();
    expect(calls).toEqual([
      expect.objectContaining({
        path: "/api/v1/ats/documents/{document_id}/file",
        pathParams: { document_id: 1 },
      }),
    ]);
    expect(openPdf).toHaveBeenCalledTimes(1);

    expect(within(toolbar).getByText("100%")).toBeVisible();
    await userEvent.click(within(toolbar).getByRole("button", { name: "Zoom in" }));
    expect(within(toolbar).getByText("125%")).toBeVisible();
    await userEvent.click(within(toolbar).getByRole("button", { name: "Zoom out" }));
    await userEvent.click(within(toolbar).getByRole("button", { name: "Zoom out" }));
    expect(within(toolbar).getByText("75%")).toBeVisible();

    expect(within(toolbar).getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(within(toolbar).getByText("1 / 2")).toBeVisible();
    await userEvent.click(within(toolbar).getByRole("button", { name: "Next page" }));
    expect(within(toolbar).getByText("2 / 2")).toBeVisible();
    expect(within(toolbar).getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(
      screen.getByRole("img", { name: "Page 2 of 2 of Android_Engineer_CV.pdf" }),
    ).toBeInTheDocument();
  });

  it("highlights the selected issue's boxes, placed in percent of the page", async () => {
    serveFile();
    renderAts(<DocumentPreview review={pdfReview()} selected={contact} />);
    await screen.findByRole("img", { name: /Page 1 of 2/ });
    const marks = screen.getAllByTestId("cv-highlight");
    expect(marks).toHaveLength(2);
    // [56.7, 26.9, 326.2, 35.9] with 2 pt of room on each side, on an A4 page.
    expect(parseFloat(marks[0]!.style.left)).toBeCloseTo((54.7 / A4.width) * 100, 3);
    expect(parseFloat(marks[0]!.style.top)).toBeCloseTo((24.9 / A4.height) * 100, 3);
    expect(parseFloat(marks[0]!.style.width)).toBeCloseTo((273.5 / A4.width) * 100, 3);
    expect(screen.getByText(/Highlighted on this page: Contact details/)).toBeInTheDocument();
    expect(screen.queryByTestId("cv-preview-unmarked")).not.toBeInTheDocument();
  });

  it("turns to the page of the selected issue", async () => {
    serveFile();
    const onSecondPage = { ...contact, page: 2 };
    renderAts(<DocumentPreview review={pdfReview()} selected={onSecondPage} />);
    expect(await screen.findByRole("img", { name: /Page 2 of 2/ })).toBeInTheDocument();
    expect(screen.getAllByTestId("cv-highlight")).toHaveLength(2);

    // Turning back keeps the issue open but shows where it is.
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(screen.queryByTestId("cv-highlight")).not.toBeInTheDocument();
    expect(screen.getByTestId("cv-preview-unmarked")).toHaveTextContent(
      "This issue is marked on page 2.",
    );
  });

  it("draws no box for an issue without an exact place in the file", async () => {
    serveFile();
    const columns = makeFinding({ key: "columns:page1", page: null, boxes: [] });
    renderAts(<DocumentPreview review={pdfReview()} selected={columns} />);
    await screen.findByRole("img", { name: /Page 1 of 2/ });
    expect(screen.queryByTestId("cv-highlight")).not.toBeInTheDocument();
    expect(screen.getByTestId("cv-preview-unmarked")).toHaveTextContent(
      "This issue is not marked on the page: it has no single exact place in the file.",
    );
  });

  it("falls back to the reading-order page when pdf.js cannot read the file", async () => {
    serveFile();
    vi.mocked(openPdf).mockRejectedValue(new Error("Invalid PDF structure"));
    renderAts(<DocumentPreview review={pdfReview()} selected={makeFinding()} />);
    expect(await screen.findByTestId("cv-reading-order-page")).toBeInTheDocument();
    expect(
      screen.getByText(
        "The page could not be drawn here, so this is its text in the order a parser reads it.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Zoom in" })).not.toBeInTheDocument();
  });

  it("falls back as well when the file itself cannot be loaded", async () => {
    serveApi({});
    renderAts(<DocumentPreview review={pdfReview()} selected={null} />);
    expect(await screen.findByTestId("cv-reading-order-page")).toBeInTheDocument();
    expect(openPdf).not.toHaveBeenCalled();
  });
});

describe("DocumentPreview: a Word file", () => {
  it("shows the reading-order view as a page and never asks for a PDF", async () => {
    const calls = serveFile();
    const review = makeReview({ document: makeDocument({ file_type: "docx" }) });
    renderAts(<DocumentPreview review={review} selected={makeFinding()} />);
    const page = screen.getByRole("list", { name: "Your CV in the order a parser reads it" });
    expect(within(page).getAllByRole("listitem")).toHaveLength(review.reading_order.length);
    // The selected issue's lines (5–8 as shown, 4–7 as indexes) are highlighted.
    await waitFor(() => expect(page.querySelectorAll("li[data-highlighted]")).toHaveLength(4));
    expect(
      screen.getByText(
        "A Word file has no fixed pages: this is its text in the order a parser reads it.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Zoom in" })).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
    expect(openPdf).not.toHaveBeenCalled();
  });
});
