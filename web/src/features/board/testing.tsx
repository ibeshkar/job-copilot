// What: helpers for the component tests of the board, first-run, memory, settings and help
//       features: a fake API keyed by "METHOD path", a signed-in user, and builders for the
//       objects the API returns.
// Why: the tests mock the API at the shared client (no network) and render inside the same
//      providers as the app.
// Used by: src/features/{board,onboarding,memory,settings,help}/*.test.tsx only.

import type { ReactElement } from "react";
import { vi } from "vitest";

import { UserContext } from "@/hooks/useSession";
import { api, type Schemas, type UserOut } from "@/lib/api";
import { okResult } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

// jsdom has no `document.fonts`; Mantine's autosizing <Textarea> listens on it.
if (typeof document !== "undefined" && !("fonts" in document)) {
  Object.defineProperty(document, "fonts", {
    configurable: true,
    value: { addEventListener: () => undefined, removeEventListener: () => undefined },
  });
}

export const TEST_USER: UserOut = { id: 7, email: "ada@example.com", display_name: "Ada Example" };

export interface FakeCall {
  method: string;
  path: string;
  body?: unknown;
  params?: { path?: Record<string, unknown>; query?: Record<string, unknown> };
}

type Init = { body?: unknown; params?: FakeCall["params"] } | undefined;
/** Returns the response body, or throws an `ApiError`. */
export type FakeHandler = (call: FakeCall) => unknown;

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;

/**
 * Replaces the shared client's methods. `routes` maps "METHOD /api/v1/path/{param}" (the path
 * template, as the pages call it) to a handler. An unknown route fails the test loudly.
 */
export function serveApi(routes: Record<string, FakeHandler>): FakeCall[] {
  const calls: FakeCall[] = [];
  for (const method of METHODS) {
    const answer = async (path: string, init?: Init) => {
      const call: FakeCall = { method, path, body: init?.body, params: init?.params };
      calls.push(call);
      const handler = routes[`${method} ${path}`];
      if (!handler) throw new Error(`Unexpected API call in a test: ${method} ${path}`);
      const data = await handler(call);
      return okResult(data === undefined ? {} : data, method === "DELETE" ? 204 : 200);
    };
    (
      vi.spyOn(api, method) as unknown as { mockImplementation: (fn: unknown) => void }
    ).mockImplementation(answer);
  }
  return calls;
}

export function callsTo(calls: FakeCall[], method: string, path: string): FakeCall[] {
  return calls.filter((call) => call.method === method && call.path === path);
}

/** Renders inside the app's providers with a signed-in user (`useUser()` works). */
export function renderSignedIn(ui: ReactElement) {
  return renderWithProviders(<UserContext.Provider value={TEST_USER}>{ui}</UserContext.Provider>);
}

export function makeCard(overrides: Partial<Schemas["JobCard"]> = {}): Schemas["JobCard"] {
  return {
    id: 1,
    title: "Data Analyst",
    company: "Lumen Health",
    company_known: true,
    status: "saved",
    stage: "not_started",
    waiting_for_you: false,
    fit_score: null,
    fit_band: null,
    review_action: null,
    next_action: null,
    next_action_date: null,
    next_action_at: null,
    notes: "",
    salary: null,
    location: null,
    work_mode: "unknown",
    company_domain: null,
    url: null,
    listing_id: null,
    cv_revision_id: null,
    status_source: "manual",
    status_changed_at: null,
    applied_at: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

const LABELS: Record<string, string> = {
  saved: "Saved",
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
};

export function makeBoard(cards: Schemas["JobCard"][]): Schemas["Board"] {
  return {
    columns: Object.entries(LABELS).map(([status, label]) => ({
      status,
      label,
      cards: cards.filter((card) => card.status === status),
    })),
    total: cards.length,
  };
}

export function makeOnboarding(
  overrides: Partial<Schemas["OnboardingStatus"]> = {},
): Schemas["OnboardingStatus"] {
  const base: Schemas["OnboardingStatus"] = {
    has_profile: true,
    has_documents: true,
    has_preferences: false,
    document_count: 1,
    chunk_count: 4,
    is_ready: true,
    message: "",
    steps: [],
    next_step: null,
    demo_available: true,
  };
  const merged = { ...base, ...overrides };
  return {
    ...merged,
    steps: [
      { id: "profile", label: "Your profile", done: merged.has_profile, required: true },
      {
        id: "documents",
        label: "Your CV and documents",
        done: merged.has_documents,
        required: true,
      },
      {
        id: "preferences",
        label: "Writing preferences",
        done: merged.has_preferences,
        required: false,
      },
    ],
  };
}

export function makeTransition(
  overrides: Partial<Schemas["TransitionOut"]> = {},
): Schemas["TransitionOut"] {
  return {
    applied: true,
    job_id: 1,
    from_status: "saved",
    to_status: "applied",
    reason: "Moved by you",
    event_id: 11,
    ...overrides,
  };
}
