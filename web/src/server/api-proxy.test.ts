// @vitest-environment node
import { describe, expect, it, vi } from "vitest";

import { ACTIVE_DOCUMENT_CSP, apiOrigin, forwardToApi, targetUrl } from "./api-proxy";

const API = "http://api.internal:8000";
const WEB = "https://app.example";

type FetchCall = { url: URL; init: RequestInit & { duplex?: string } };

/** A backend stand-in that records what it was asked and answers with `response`. */
function backend(
  respond: (call: FetchCall) => Response | Promise<Response> = () => Response.json({ ok: true }),
) {
  const calls: FetchCall[] = [];
  const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const call = { url: new URL(String(input)), init: init ?? {} };
    calls.push(call);
    return respond(call);
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

function forward(request: Request, fetchImpl: typeof fetch, timeoutMs?: number): Promise<Response> {
  return forwardToApi(request, { origin: API, fetchImpl, timeoutMs });
}

describe("apiOrigin", () => {
  it("defaults to the local API and keeps only the origin", () => {
    expect(apiOrigin({})).toBe("http://127.0.0.1:8000");
    expect(apiOrigin({ API_ORIGIN: " http://api:8000/some/path/ " })).toBe("http://api:8000");
  });

  it("refuses anything that is not http(s)", () => {
    expect(() => apiOrigin({ API_ORIGIN: "file:///etc/passwd" })).toThrow();
    expect(() => apiOrigin({ API_ORIGIN: "not a url" })).toThrow();
  });
});

describe("targetUrl (not an open proxy)", () => {
  it("keeps path and query, on the configured origin", () => {
    const target = targetUrl(new URL(`${WEB}/api/v1/jobs?status=saved&q=a%20b`), API);
    expect(target?.href).toBe(`${API}/api/v1/jobs?status=saved&q=a%20b`);
  });

  it.each([
    ["a page path", `${WEB}/board`],
    ["the bare prefix without slash", `${WEB}/api`],
    ["a look-alike prefix", `${WEB}/apiary/x`],
    ["dot segments that leave /api", `${WEB}/api/../admin`],
    ["encoded dot segments that leave /api", `${WEB}/api/%2e%2e/admin`],
  ])("refuses %s", (_name, url) => {
    expect(targetUrl(new URL(url), API)).toBeNull();
  });

  it.each([
    ["a host in the path", `${WEB}/api//evil.example/x`],
    ["a backslash host", `${WEB}/api/\\\\evil.example/x`],
    ["an absolute URL in the path", `${WEB}/api/http://evil.example/x`],
    ["an @ in the path", `${WEB}/api/@evil.example/x`],
  ])("never leaves the API host for %s", (_name, url) => {
    const target = targetUrl(new URL(url), API);
    expect(target?.origin ?? API).toBe(API);
    if (target) expect(target.pathname.startsWith("/api/")).toBe(true);
  });
});

describe("forwardToApi", () => {
  it("forwards method, path, query, cookies and the app's headers", async () => {
    const { calls, fetchImpl } = backend();
    const request = new Request(`${WEB}/api/v1/auth/me?x=1`, {
      headers: {
        cookie: "jc_session=abc; other=1",
        "x-requested-with": "jobcopilot",
        "idempotency-key": "key-1",
        accept: "application/json",
      },
    });
    const response = await forward(request, fetchImpl);

    expect(response.status).toBe(200);
    expect(calls).toHaveLength(1);
    const { url, init } = calls[0]!;
    expect(url.href).toBe(`${API}/api/v1/auth/me?x=1`);
    expect(init.method).toBe("GET");
    expect(init.redirect).toBe("manual");
    expect(init.body).toBeUndefined();
    const headers = new Headers(init.headers);
    expect(headers.get("cookie")).toBe("jc_session=abc; other=1");
    expect(headers.get("x-requested-with")).toBe("jobcopilot");
    expect(headers.get("idempotency-key")).toBe("key-1");
    expect(headers.get("x-forwarded-host")).toBe("app.example");
    expect(headers.get("x-forwarded-proto")).toBe("https");
  });

  it("drops host, hop-by-hop, Connection-listed and Next-internal request headers", async () => {
    const { calls, fetchImpl } = backend();
    const request = new Request(`${WEB}/api/v1/auth/me`, {
      headers: {
        connection: "keep-alive, x-secret-hop",
        "keep-alive": "timeout=5",
        "x-secret-hop": "1",
        "proxy-authorization": "Basic abc",
        te: "trailers",
        upgrade: "websocket",
        "accept-encoding": "gzip",
        "x-middleware-subrequest": "1",
        "x-nonce": "n",
        "x-custom": "kept",
      },
    });
    await forward(request, fetchImpl);

    const headers = new Headers(calls[0]!.init.headers);
    for (const name of [
      "host",
      "connection",
      "keep-alive",
      "x-secret-hop",
      "proxy-authorization",
      "te",
      "upgrade",
      "accept-encoding",
      "content-length",
      "x-middleware-subrequest",
      "x-nonce",
    ]) {
      expect(headers.has(name), name).toBe(false);
    }
    expect(headers.get("x-custom")).toBe("kept");
  });

  it("streams the request body instead of buffering it", async () => {
    const chunks = ["--boundary\r\n", "file bytes ".repeat(1000), "\r\n--boundary--"];
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
        controller.close();
      },
    });
    let received = "";
    const { calls, fetchImpl } = backend(async ({ init }) => {
      received = await new Response(init.body as ReadableStream).text();
      return Response.json({ id: 1 }, { status: 201 });
    });
    const request = new Request(`${WEB}/api/v1/documents`, {
      method: "POST",
      headers: {
        "content-type": "multipart/form-data; boundary=boundary",
        "content-length": String(chunks.join("").length),
      },
      body: stream,
      duplex: "half",
    } as RequestInit);
    const response = await forward(request, fetchImpl);

    expect(response.status).toBe(201);
    const { init } = calls[0]!;
    expect(init.duplex).toBe("half");
    expect(init.body).toBeInstanceOf(ReadableStream);
    expect(received).toBe(chunks.join(""));
    const headers = new Headers(init.headers);
    expect(headers.get("content-type")).toBe("multipart/form-data; boundary=boundary");
    // The declared length goes along: the API refuses uploads without one.
    expect(headers.get("content-length")).toBe(String(chunks.join("").length));
  });

  it("forwards a declared body length only when it is a plain number and there is a body", async () => {
    const { calls, fetchImpl } = backend();
    await forward(
      new Request(`${WEB}/api/v1/jobs`, {
        method: "POST",
        headers: { "content-length": "2, 2" },
        body: "{}",
      }),
      fetchImpl,
    );
    await forward(
      new Request(`${WEB}/api/v1/jobs`, { headers: { "content-length": "7" } }),
      fetchImpl,
    );
    expect(new Headers(calls[0]!.init.headers).has("content-length")).toBe(false);
    expect(new Headers(calls[1]!.init.headers).has("content-length")).toBe(false);
  });

  it("passes every Set-Cookie through on its own", async () => {
    const upstreamHeaders = new Headers({ "content-type": "application/json" });
    upstreamHeaders.append("set-cookie", "jc_session=tok; Path=/; HttpOnly; SameSite=lax");
    upstreamHeaders.append("set-cookie", "other=1; Path=/");
    const { fetchImpl } = backend(
      () => new Response("{}", { status: 200, headers: upstreamHeaders }),
    );
    const response = await forward(
      new Request(`${WEB}/api/v1/auth/login`, { method: "POST", body: "{}" }),
      fetchImpl,
    );
    expect(response.headers.getSetCookie()).toEqual([
      "jc_session=tok; Path=/; HttpOnly; SameSite=lax",
      "other=1; Path=/",
    ]);
  });

  it("drops hop-by-hop and re-framing response headers, keeps the rest", async () => {
    const { fetchImpl } = backend(
      () =>
        new Response("{}", {
          status: 200,
          headers: {
            "content-type": "application/json",
            "content-encoding": "gzip",
            "content-length": "999",
            connection: "close",
            "transfer-encoding": "chunked",
            "x-request-id": "r1",
          },
        }),
    );
    const response = await forward(new Request(`${WEB}/api/health`), fetchImpl);
    expect(response.headers.has("content-encoding")).toBe(false);
    expect(response.headers.has("content-length")).toBe(false);
    expect(response.headers.has("connection")).toBe(false);
    expect(response.headers.has("transfer-encoding")).toBe(false);
    expect(response.headers.get("x-request-id")).toBe("r1");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(response.headers.has("content-security-policy")).toBe(false);
  });

  it("locks down an answer that a browser would render as a document", async () => {
    const { fetchImpl } = backend(
      () =>
        new Response("<script>alert(1)</script>", {
          status: 200,
          headers: { "content-type": "text/html; charset=utf-8" },
        }),
    );
    const response = await forward(new Request(`${WEB}/api/v1/docs`), fetchImpl);
    expect(response.headers.get("content-security-policy")).toBe(ACTIVE_DOCUMENT_CSP);
    expect(ACTIVE_DOCUMENT_CSP).toContain("default-src 'none'");
    expect(ACTIVE_DOCUMENT_CSP).toContain("sandbox");
  });

  it("hands a backend redirect to the browser without following it", async () => {
    const { calls, fetchImpl } = backend(
      () =>
        new Response(null, { status: 307, headers: { location: "https://accounts.example/o" } }),
    );
    const response = await forward(new Request(`${WEB}/api/v1/gmail/connect`), fetchImpl);
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe("https://accounts.example/o");
    expect(calls).toHaveLength(1);
  });

  it("answers 204 without a body", async () => {
    const { fetchImpl } = backend(() => new Response(null, { status: 204 }));
    const response = await forward(
      new Request(`${WEB}/api/v1/auth/logout`, { method: "POST" }),
      fetchImpl,
    );
    expect(response.status).toBe(204);
    expect(response.body).toBeNull();
  });

  it("does not contact the backend for a path outside /api/", async () => {
    const { calls, fetchImpl } = backend();
    const response = await forward(new Request(`${WEB}/api/../admin`), fetchImpl);
    expect(response.status).toBe(404);
    expect(calls).toHaveLength(0);
    expect(await response.json()).toEqual({
      error: { code: "not_found", message: "That address doesn't exist.", retryable: false },
    });
  });

  it("answers 502 in the API error shape when the backend is unreachable", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    const response = await forward(new Request(`${WEB}/api/v1/auth/me?code=secret`), fetchImpl);
    expect(response.status).toBe(502);
    const body = (await response.json()) as { error: { code: string; retryable: boolean } };
    expect(body.error.code).toBe("api_unreachable");
    expect(body.error.retryable).toBe(true);
    // The log never contains the URL (it can carry an OAuth code).
    expect(JSON.stringify(quiet.mock.calls)).not.toContain("secret");
  });

  it("answers 504 when the backend does not start answering in time", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const fetchImpl = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          );
        }),
    ) as unknown as typeof fetch;
    const response = await forward(new Request(`${WEB}/api/v1/slow`), fetchImpl, 5);
    expect(response.status).toBe(504);
    const body = (await response.json()) as { error: { code: string; retryable: boolean } };
    expect(body.error).toMatchObject({ code: "api_timeout", retryable: true });
  });

  it("answers 502 (and does not throw) when API_ORIGIN is unusable", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { calls, fetchImpl } = backend();
    const response = await forwardToApi(new Request(`${WEB}/api/health`), {
      origin: "file:///etc/passwd",
      fetchImpl,
    });
    expect(response.status).toBe(502);
    expect(calls).toHaveLength(0);
  });
});
