import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { StartView, carriedQuery, describeDocument } from "./StartView";
import { DISCLAIMER, makeDocument, makeReview, makeRubric, renderAts, serveApi } from "./testing";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/cv",
}));

beforeEach(() => {
  router.push.mockClear();
});

const pdf = (name = "cv.pdf") => new File(["%PDF-1.4 test"], name, { type: "application/pdf" });

function routes(overrides: Record<string, () => unknown> = {}) {
  return {
    "GET /api/v1/auth/status": () => ({ registration_open: false, offline_mode: false }),
    "GET /api/v1/ats/documents": () => [],
    "GET /api/v1/ats/rubric": () => makeRubric(),
    ...overrides,
  };
}

function fileInput(): HTMLInputElement {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error("no file input");
  return input;
}

describe("StartView", () => {
  it("makes uploading the obvious first action and says what the limits are", async () => {
    serveApi(routes());
    renderAts(<StartView />);
    expect(screen.getByRole("heading", { level: 1, name: "CV Studio" })).toBeInTheDocument();
    expect(screen.getByText("Upload your CV")).toBeInTheDocument();
    expect(screen.getByText(/PDF or DOCX, up to 5 MB and 30 pages/)).toBeInTheDocument();
    expect(fileInput().accept).toContain(".pdf");
    expect(fileInput().accept).toContain(".docx");
    expect(await screen.findByRole("heading", { name: "No CV reviewed yet" })).toBeInTheDocument();
    expect(await screen.findByTestId("ats-disclaimer")).toHaveTextContent(DISCLAIMER);
    // Sample CVs are for the offline demo only.
    expect(screen.queryByRole("heading", { name: "Try a sample CV" })).not.toBeInTheDocument();
  });

  it("uploads the file and opens its review", async () => {
    const calls = serveApi(
      routes({
        "POST /api/v1/ats/documents": () => makeReview({ document: makeDocument({ id: 12 }) }),
      }),
    );
    renderAts(<StartView listing="7" job="3" />);
    await userEvent.upload(fileInput(), pdf());
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith("/cv/12?tab=tailor&listing=7&job=3"),
    );
    expect(calls.find((call) => call.method === "POST")?.path).toBe("/api/v1/ats/documents");
  });

  it("shows the server's reason beside the dropzone, for the file that was refused", async () => {
    serveApi(
      routes({
        "POST /api/v1/ats/documents": () => {
          throw apiError(422, {
            code: "document_rejected",
            message: "That file isn't really a PDF file. Is it renamed?",
          });
        },
      }),
    );
    renderAts(<StartView />);
    await userEvent.upload(fileInput(), pdf("renamed.pdf"));
    const problems = await screen.findByRole("alert", { name: "Files that were not added" });
    expect(problems).toHaveTextContent(
      "renamed.pdf: That file isn't really a PDF file. Is it renamed?",
    );
    expect(router.push).not.toHaveBeenCalled();
  });

  it("refuses a wrong type in the browser with a specific message", async () => {
    const calls = serveApi(routes());
    renderAts(<StartView />);
    await userEvent.upload(fileInput(), new File(["hello"], "notes.txt", { type: "text/plain" }), {
      applyAccept: false,
    });
    const problems = await screen.findByRole("alert", { name: "Files that were not added" });
    expect(problems).toHaveTextContent("notes.txt: Not a supported type. Use PDF or DOCX.");
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("offers sample CVs, labelled as fixture data, only in offline mode", async () => {
    const calls = serveApi(
      routes({
        "GET /api/v1/auth/status": () => ({ registration_open: false, offline_mode: true }),
        "GET /api/v1/ats/fixtures": () => [
          {
            name: "two_column_header_table.pdf",
            file_type: "pdf",
            title: "Two-column CV (PDF)",
            description: "A sidebar layout stored row by row.",
          },
        ],
        "POST /api/v1/ats/fixtures/review": () =>
          makeReview({ document: makeDocument({ id: 8, data_origin: "fixture" }) }),
      }),
    );
    renderAts(<StartView />);
    const samples = await screen.findByRole("region", { name: "Try a sample CV" });
    expect(within(samples).getByText("Fixture data")).toBeInTheDocument();
    await userEvent.click(
      await within(samples).findByRole("button", {
        name: "Review the sample: Two-column CV (PDF)",
      }),
    );
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/cv/8"));
    expect(calls.find((call) => call.path.endsWith("/fixtures/review"))?.body).toEqual({
      name: "two_column_header_table.pdf",
    });
  });

  it("lists earlier reviews to reopen and deletes one only after confirmation", async () => {
    let documents = [
      makeDocument({ id: 1 }),
      makeDocument({
        id: 2,
        filename: "scan.pdf",
        status: "insufficient_text",
        data_origin: "fixture",
      }),
    ];
    const calls = serveApi(
      routes({
        "GET /api/v1/ats/documents": () => documents,
        "DELETE /api/v1/ats/documents/{document_id}": () => {
          documents = documents.filter((document) => document.id !== 1);
          return undefined;
        },
      }),
    );
    renderAts(<StartView />);
    const list = await screen.findByRole("list", { name: "Earlier reviews" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("two_column_header_table.pdf");
    expect(rows[0]).toHaveTextContent(
      "1 finding blocks parsing · 4 may lose information · 1 cosmetic · 4 edits to decide",
    );
    expect(rows[1]).toHaveTextContent("No readable text (a scan or an image). Not reviewed.");
    expect(within(rows[1]!).getByText("Fixture data")).toBeInTheDocument();
    expect(
      within(rows[0]!).getByRole("link", {
        name: "Open the review of two_column_header_table.pdf",
      }),
    ).toHaveAttribute("href", "/cv/1");

    await userEvent.click(
      within(rows[0]!).getByRole("button", {
        name: "Delete the review of two_column_header_table.pdf",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Delete this CV review?" });
    expect(dialog).toHaveTextContent(/all its revisions \(including the original\)/);
    expect(calls.some((call) => call.method === "DELETE")).toBe(false);

    await userEvent.click(within(dialog).getByRole("button", { name: "Delete review" }));
    await waitFor(() =>
      expect(
        within(screen.getByRole("list", { name: "Earlier reviews" })).getAllByRole("listitem"),
      ).toHaveLength(1),
    );
    expect(calls.find((call) => call.method === "DELETE")).toMatchObject({
      pathParams: { document_id: 1 },
    });
  });

  it("carries only well-formed job references to the review", () => {
    expect(carriedQuery({ listing: "7", job: "3" })).toBe("?tab=tailor&listing=7&job=3");
    expect(carriedQuery({ job: "3" })).toBe("?tab=tailor&job=3");
    expect(carriedQuery({ listing: "7&tab=export", job: "x" })).toBe("");
    expect(carriedQuery({})).toBe("");
  });

  it("describes a reviewed file in counts only", () => {
    expect(describeDocument(makeDocument({ findings_blocking: 0, suggestions_pending: 0 }))).toBe(
      "0 findings block parsing · 4 may lose information · 1 cosmetic · no edit to decide",
    );
  });
});
