// What: a fake API for component tests of this feature — routes the shared client's calls by
//       "METHOD path-template" to handlers and records them.
// Why: components are tested against the client they really use, without a network.

import { vi } from "vitest";

import { api } from "@/lib/api";
import { apiError, okResult } from "@/test/fixtures";

export interface FakeCall {
  method: string;
  path: string;
  body?: unknown;
  params?: {
    path?: Record<string, unknown>;
    query?: Record<string, unknown>;
    header?: Record<string, unknown>;
  };
}

type Handler = (call: FakeCall) => unknown;

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;

/** Installs the handlers. A call without a handler answers 404. Returns the recorded calls. */
export function serveApi(routes: Record<string, Handler>): FakeCall[] {
  const calls: FakeCall[] = [];
  for (const method of METHODS) {
    const answer = async (path: string, init?: Omit<FakeCall, "method" | "path">) => {
      const call: FakeCall = { method, path, body: init?.body, params: init?.params };
      calls.push(call);
      const handler = routes[`${method} ${path}`];
      if (!handler) throw apiError(404, { message: `No handler for ${method} ${path}` });
      return okResult(await handler(call));
    };
    (
      vi.spyOn(api, method) as unknown as { mockImplementation: (fn: unknown) => void }
    ).mockImplementation(answer);
  }
  return calls;
}

export function callsTo(calls: FakeCall[], method: string, pathPart: string): FakeCall[] {
  return calls.filter((call) => call.method === method && call.path.includes(pathPart));
}
