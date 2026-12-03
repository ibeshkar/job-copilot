// @vitest-environment node
// Node environment: the upload goes through Node's own Request/FormData/File, as in a browser
// all three come from the same implementation (jsdom's File does not mix with Node's Request).
import { describe, expect, it } from "vitest";

import {
  createApiClient,
  downloadFileName,
  idempotencyHeader,
  unwrap,
  uploadBody,
} from "@/lib/api";

const BASE = "http://localhost";

describe("uploadBody", () => {
  it("sends files as multipart form data with the CSRF header and the idempotency key", async () => {
    let received: Request | null = null;
    const client = createApiClient({
      baseUrl: BASE,
      fetch: async (request) => {
        received = request.clone();
        return Response.json(
          { id: "run-1", kind: "ingest", subject: "documents", status: "queued", progress: [] },
          { status: 202 },
        );
      },
    });
    const files = [
      new File(["%PDF-1.7 cv"], "cv.pdf", { type: "application/pdf" }),
      new File(["notes"], "notes.txt", { type: "text/plain" }),
    ];
    const run = unwrap(
      await client.POST("/api/v1/documents", {
        ...uploadBody({ files }),
        params: { header: idempotencyHeader("key-1") },
      }),
    );

    expect(run.id).toBe("run-1");
    const request = received as unknown as Request;
    expect(request.method).toBe("POST");
    expect(request.headers.get("content-type")).toMatch(/^multipart\/form-data; boundary=/);
    expect(request.headers.get("x-requested-with")).toBe("jobcopilot");
    expect(request.headers.get("idempotency-key")).toBe("key-1");
    const form = await request.formData();
    const sent = form.getAll("files") as File[];
    expect(sent.map((file) => file.name)).toEqual(["cv.pdf", "notes.txt"]);
    expect(await sent[0]!.text()).toBe("%PDF-1.7 cv");
  });
});

describe("downloadFileName", () => {
  const withHeader = (value: string) =>
    new Response(null, { headers: { "content-disposition": value } });

  it("reads plain and encoded names and falls back", () => {
    expect(downloadFileName(withHeader('attachment; filename="letter.pdf"'), "x.pdf")).toBe(
      "letter.pdf",
    );
    expect(
      downloadFileName(
        withHeader("attachment; filename*=UTF-8''Anschreiben%20M%C3%BCller.pdf"),
        "x.pdf",
      ),
    ).toBe("Anschreiben Müller.pdf");
    expect(downloadFileName(new Response(null), "x.pdf")).toBe("x.pdf");
  });

  it("removes path parts from a name the server sent", () => {
    expect(downloadFileName(withHeader('attachment; filename="../../etc/passwd"'), "x")).toBe(
      "....etcpasswd",
    );
  });
});
