// What: helpers for the component tests of the chat and interview pages: a fake API behind
//       the shared client (routes by "METHOD path-template", records every call), a renderer
//       with a signed-in user, and builders for API objects.
// Why: the pages are tested against the client they really use, without a network.
// Used by: src/features/chat/*.test.tsx, src/features/interview/*.test.tsx.

import type { RenderResult } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { UserContext } from "@/hooks/useSession";
import { api, type RunOut } from "@/lib/api";
import { apiError, makeRun, okResult } from "@/test/fixtures";
import { renderWithProviders, type ProviderOptions } from "@/test/render";

import type { ChatTool, PendingAction, PendingApproval, Thread } from "./api";

// jsdom has no `document.fonts`; Mantine's autosizing <Textarea> listens on it.
if (typeof document !== "undefined" && !("fonts" in document)) {
  Object.defineProperty(document, "fonts", {
    configurable: true,
    value: { addEventListener: () => undefined, removeEventListener: () => undefined },
  });
}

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

/**
 * Installs the handlers. A handler returns the response body, or throws an `ApiError`
 * (`apiError(409, { code: … })`). A call without a handler answers 404.
 */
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
    const spy = vi.spyOn(api, method) as unknown as { mockImplementation: (fn: unknown) => void };
    spy.mockImplementation(answer);
  }
  return calls;
}

export function callsTo(calls: FakeCall[], method: string, path: string): FakeCall[] {
  return calls.filter((call) => call.method === method && call.path === path);
}

export const TEST_USER = { id: 7, email: "ada@example.com", display_name: "Ada Example" };

/** Renders inside the app's providers with a signed-in user (`useUser()` works). */
export function renderSignedIn(ui: ReactElement, options: ProviderOptions = {}): RenderResult {
  return renderWithProviders(
    <UserContext.Provider value={TEST_USER}>{ui}</UserContext.Provider>,
    options,
  );
}

// ---------------------------------------------------------------- builders

export const THREAD_ID = "chat-0123456789ab";

export function makeThread(overrides: Partial<Thread> = {}): Thread {
  return {
    id: THREAD_ID,
    title: "New chat",
    updated_at: "2026-01-05T09:00:00Z",
    messages: [],
    pending_approval: null,
    can_retry: false,
    latest_run: null,
    ...overrides,
  };
}

export function makeTool(overrides: Partial<ChatTool> = {}): ChatTool {
  return {
    name: "experience",
    label: "Search my experience",
    description: "Looks in your documents.",
    default_enabled: true,
    available: true,
    needs_approval: false,
    enabled: true,
    ...overrides,
  };
}

export const MODEL_URL = "https://jobs.example.com/postings/42?ref=mail&utm=model";

export function urlAction(overrides: Partial<PendingAction> = {}): PendingAction {
  return {
    id: "call_1",
    kind: "url_fetch",
    tool: "fetch_job_posting",
    label: "Read job postings",
    summary: `Open this link and read the job posting: ${MODEL_URL}`,
    url: MODEL_URL,
    args: { url_or_text: MODEL_URL },
    ...overrides,
  };
}

export function trackerAction(overrides: Partial<PendingAction> = {}): PendingAction {
  return {
    id: "call_2",
    kind: "tracker_update",
    tool: "update_tracker",
    label: "Read and update my tracker",
    summary: "Job #3 (Junior AI Engineer at Lumen Health): move to Applied",
    url: "",
    args: { job_id: 3, status: "applied" },
    ...overrides,
  };
}

export function makeApproval(
  actions: PendingAction[] = [urlAction()],
  approvalId = "apr-000000000000000000000001",
): PendingApproval {
  return { approval_id: approvalId, actions };
}

export function chatRun(overrides: Partial<RunOut> = {}): RunOut {
  return makeRun({ id: "run-chat-1", kind: "chat", subject: `chat:${THREAD_ID}`, ...overrides });
}
