import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createApiClient,
  idempotencyHeader,
  setUnauthorizedHandler,
  unauthorizedRedirectTarget,
  unwrap,
} from "@/lib/api";

const BASE = "http://localhost";

function clientAnswering(respond: (request: Request) => Response | Promise<Response>) {
  const requests: Request[] = [];
  const client = createApiClient({
    baseUrl: BASE,
    fetch: async (request) => {
      requests.push(request.clone());
      return respond(request);
    },
  });
  return { client, requests };
}

function errorBody(error: Record<string, unknown>, status: number): Response {
  return Response.json({ error }, { status });
}

describe("api client", () => {
  let restore: (() => void) | null = null;
  afterEach(() => {
    restore?.();
    restore = null;
  });

  it("sends the CSRF header and same-origin credentials on every request", async () => {
    const { client, requests } = clientAnswering(() =>
      Response.json({ id: 1, email: "a@example.com", display_name: "A" }),
    );
    const user = unwrap(await client.GET("/api/v1/auth/me"));
    await client.POST("/api/v1/auth/login", { body: { email: "a@example.com", password: "pw" } });

    expect(user.email).toBe("a@example.com");
    expect(requests).toHaveLength(2);
    for (const request of requests) {
      expect(request.headers.get("x-requested-with")).toBe("jobcopilot");
      expect(request.credentials).toBe("same-origin");
      // Only ever this origin: the path is used as it is.
      expect(new URL(request.url).origin).toBe(BASE);
    }
    expect(new URL(requests[1]!.url).pathname).toBe("/api/v1/auth/login");
    expect(await requests[1]!.json()).toEqual({ email: "a@example.com", password: "pw" });
  });

  it("turns the API error shape into a typed ApiError", async () => {
    const { client } = clientAnswering(() =>
      errorBody(
        {
          code: "invalid_input",
          message: "Please check the form.",
          fields: { email: "This email is already registered." },
          retryable: false,
        },
        422,
      ),
    );
    const failure = await client
      .POST("/api/v1/auth/register", {
        body: { display_name: "", email: "a@example.com", password: "long-enough-pw" },
      })
      .catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    const error = failure as ApiError;
    expect(error.code).toBe("invalid_input");
    expect(error.message).toBe("Please check the form.");
    expect(error.status).toBe(422);
    expect(error.retryable).toBe(false);
    expect(error.fields).toEqual({ email: "This email is already registered." });
    expect(error.hasFieldErrors).toBe(true);
  });

  it("gives a safe message when the answer is not the API shape", async () => {
    const { client } = clientAnswering(
      () =>
        new Response("<html>Bad Gateway</html>", {
          status: 502,
          headers: { "content-type": "text/html" },
        }),
    );
    const error = (await client.GET("/api/v1/auth/status").catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("api_unreachable");
    expect(error.retryable).toBe(true);
    expect(error.message).not.toContain("html");
  });

  it("reports a network failure as a retryable ApiError with status 0", async () => {
    const { client } = clientAnswering(() => {
      throw new TypeError("Failed to fetch");
    });
    const error = (await client.GET("/api/v1/auth/status").catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: "network_error", status: 0, retryable: true });
  });

  it("calls the 401 handler once per unauthorised answer and still throws", async () => {
    const handler = vi.fn();
    restore = setUnauthorizedHandler(handler);
    const { client } = clientAnswering(() =>
      errorBody({ code: "not_authenticated", message: "Please sign in.", retryable: false }, 401),
    );
    const error = (await client.GET("/api/v1/auth/me").catch((e: unknown) => e)) as ApiError;
    expect(error.isUnauthorized).toBe(true);
    expect(handler).toHaveBeenCalledTimes(1);
    expect(handler.mock.calls[0]?.[0]).toBe(error);
  });

  it("does not call the 401 handler for other failures", async () => {
    const handler = vi.fn();
    restore = setUnauthorizedHandler(handler);
    const { client } = clientAnswering(() =>
      errorBody({ code: "forbidden", message: "No.", retryable: false }, 403),
    );
    await client.GET("/api/v1/auth/me").catch(() => undefined);
    expect(handler).not.toHaveBeenCalled();
  });
});

describe("unauthorizedRedirectTarget", () => {
  it("returns to the current page after sign-in", () => {
    expect(unauthorizedRedirectTarget({ pathname: "/jobs/3", search: "?tab=fit" })).toBe(
      "/login?next=%2Fjobs%2F3%3Ftab%3Dfit",
    );
  });

  it("does nothing on the sign-in pages (no redirect loop)", () => {
    expect(unauthorizedRedirectTarget({ pathname: "/login", search: "?next=%2Fboard" })).toBeNull();
    expect(unauthorizedRedirectTarget({ pathname: "/register", search: "" })).toBeNull();
  });

  it("only ever produces a path on this site", () => {
    for (const pathname of ["//evil.example", "/\\evil.example", "/board"]) {
      const target = unauthorizedRedirectTarget({ pathname, search: "" });
      expect(target?.startsWith("/login")).toBe(true);
      expect(new URL(target!, "http://localhost").origin).toBe("http://localhost");
    }
  });
});

describe("unwrap", () => {
  it("returns the data of a successful call", () => {
    expect(unwrap({ data: { a: 1 }, response: new Response(null, { status: 200 }) })).toEqual({
      a: 1,
    });
  });

  it("throws a retryable ApiError for an empty answer", () => {
    expect(() => unwrap({ response: new Response(null, { status: 200 }) })).toThrow(ApiError);
  });
});

describe("idempotencyHeader", () => {
  it("builds the header object", () => {
    expect(idempotencyHeader("k")).toEqual({ "Idempotency-Key": "k" });
  });
});
