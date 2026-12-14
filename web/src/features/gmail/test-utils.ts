// What: builders for Gmail API objects and a small router that replaces the shared API
//       client in tests (no network).
// Used by: the *.test.ts(x) files in this folder.

import { vi } from "vitest";

import { ApiError, api } from "@/lib/api";
import { okResult } from "@/test/fixtures";

import type {
  GmailConsentInfo,
  GmailEvidence,
  GmailMove,
  GmailPreview,
  GmailPreviewRow,
  GmailReviewItem,
  GmailStatus,
  JobCard,
  GmailUpdate,
  GmailUpdates,
} from "./types";

export interface CallInit {
  params?: {
    path?: Record<string, unknown>;
    query?: Record<string, unknown>;
    header?: Record<string, unknown>;
  };
  body?: unknown;
}

type Method = "GET" | "POST" | "PUT" | "DELETE";
/** The data to answer with, or a function that returns it (or throws an `ApiError`). */
export type Route = unknown | ((init: CallInit) => unknown);
export type Routes = Partial<Record<Method, Record<string, Route>>>;

export interface ApiCall {
  method: Method;
  path: string;
  init: CallInit;
}

/**
 * Replaces `api.GET/POST/PUT/DELETE`. `routes` may be changed while the test runs to play
 * "the server's state changed". A call without a route fails the request.
 */
export function mockApi(routes: Routes) {
  const calls: ApiCall[] = [];
  for (const method of ["GET", "POST", "PUT", "DELETE"] as const) {
    const implementation = async (path: string, init: CallInit = {}) => {
      calls.push({ method, path, init });
      const table = routes[method] ?? {};
      if (!(path in table)) {
        throw new ApiError({ code: "not_mocked", message: `${method} ${path}`, status: 500 });
      }
      const route = table[path];
      const data = typeof route === "function" ? (route as (i: CallInit) => unknown)(init) : route;
      return okResult(data);
    };
    vi.spyOn(api, method).mockImplementation(implementation as never);
  }
  return {
    calls,
    to: (method: Method, path: string) =>
      calls.filter((call) => call.method === method && call.path === path),
  };
}

export const P = {
  authStatus: "/api/v1/auth/status",
  status: "/api/v1/gmail/status",
  consent: "/api/v1/gmail/consent-info",
  oauthStart: "/api/v1/gmail/oauth/start",
  fixtureConnect: "/api/v1/gmail/fixture/connect",
  fixtureAdvance: "/api/v1/gmail/fixture/advance",
  labels: "/api/v1/gmail/labels",
  window: "/api/v1/gmail/window",
  preview: "/api/v1/gmail/preview",
  import: "/api/v1/gmail/import",
  sync: "/api/v1/gmail/sync",
  latestSync: "/api/v1/gmail/sync/latest",
  review: "/api/v1/gmail/review",
  accept: "/api/v1/gmail/review/{item_id}/accept",
  reject: "/api/v1/gmail/review/{item_id}/reject",
  evidence: "/api/v1/gmail/evidence",
  undo: "/api/v1/gmail/events/{event_id}/undo",
  disconnect: "/api/v1/gmail/disconnect",
  data: "/api/v1/gmail/data",
  board: "/api/v1/jobs/board",
  run: "/api/v1/runs/{run_id}",
  updates: "/api/v1/gmail/updates",
  interviewConfirm: "/api/v1/gmail/evidence/{evidence_id}/interview/confirm",
  interviewDismiss: "/api/v1/gmail/evidence/{evidence_id}/interview/dismiss",
} as const;

export const SCOPE = "https://www.googleapis.com/auth/gmail.readonly";

export function makeStatus(overrides: Partial<GmailStatus> = {}): GmailStatus {
  return {
    state: "not_connected",
    connected: false,
    reconnect_needed: false,
    configured: true,
    missing_settings: [],
    offline_mode: false,
    fixture_available: false,
    data_origin: null,
    email_masked: null,
    scope: null,
    window_after: null,
    window_before: null,
    label_id: null,
    label_name: null,
    create_cards: true,
    imported: false,
    imported_at: null,
    syncing: false,
    active_run_id: null,
    sync_interval_minutes: 15,
    last_sync_at: null,
    last_success_at: null,
    next_sync_at: null,
    last_error: null,
    evidence_count: 0,
    review_open: 0,
    has_imported_data: false,
    fixture: null,
    ...overrides,
  };
}

/** A connected mailbox; pass `imported: true` etc. to move it further. */
export function connectedStatus(overrides: Partial<GmailStatus> = {}): GmailStatus {
  return makeStatus({
    state: "connected",
    connected: true,
    data_origin: "live",
    email_masked: "a•••@example.com",
    scope: SCOPE,
    window_after: "2026-09-03",
    ...overrides,
  });
}

export function importedStatus(overrides: Partial<GmailStatus> = {}): GmailStatus {
  return connectedStatus({
    imported: true,
    imported_at: "2026-12-01T09:00:00Z",
    last_sync_at: "2026-12-02T07:00:00Z",
    last_success_at: "2026-12-02T07:00:00Z",
    next_sync_at: "2026-12-02T07:15:00Z",
    evidence_count: 9,
    has_imported_data: true,
    ...overrides,
  });
}

export function makeConsent(overrides: Partial<GmailConsentInfo> = {}): GmailConsentInfo {
  const after = overrides.window_after ?? "2026-09-03";
  const before = overrides.window_before ?? null;
  return {
    data_origin: "live",
    scope: SCOPE,
    scope_title: "Read-only access to Gmail",
    summary: "It can read messages; it cannot send, delete or change anything.",
    what_is_read: ["Only messages that match fixed searches (German and English)."],
    what_is_stored: ["Per job-related message: ids, date, sender domain, subject."],
    what_never_happens: ["No attachment is stored.", "No email content is sent to an AI model."],
    processing: "Fixed rules on this server. No AI model reads mail.",
    window_after: after,
    window_before: before,
    window_text: `Mail from ${after} ${before ? `until ${before} (exclusive)` : "until now, and new mail"}`,
    how_to_disconnect: "“Disconnect” revokes the access at Google.",
    ...overrides,
  };
}

/** Answers GET /gmail/consent-info for whatever period was asked for. */
export function consentRoute(base: Partial<GmailConsentInfo> = {}) {
  return (init: CallInit) => {
    const query = init.params?.query ?? {};
    return makeConsent({
      ...base,
      window_after: (query.window_after as string | undefined) ?? "2026-09-03",
      window_before: (query.window_before as string | undefined) ?? null,
    });
  };
}

export function makeMove(overrides: Partial<GmailMove> = {}): GmailMove {
  return {
    event_id: 7,
    from_status: "applied",
    to_status: "interview",
    evidence_at: "2026-11-20T10:30:00Z",
    source_ref: "gmail:m020",
    reason: "Interview invitation from Nordlicht Robotics, 2026-11-20 (same email thread)",
    moved_at: "2026-12-02T07:22:27Z",
    undone: false,
    can_undo: true,
    ...overrides,
  };
}

export function makeEvidence(overrides: Partial<GmailEvidence> = {}): GmailEvidence {
  return {
    id: 9,
    data_origin: "fixture",
    message_id: "m020",
    thread_id: "t001",
    date: "2026-11-20T10:30:00Z",
    direction: "received",
    sender_domain: "nordlicht-robotics.example",
    sender_name: "",
    subject: "Einladung zum Vorstellungsgespräch – Machine Learning Engineer (NR-2041)",
    kind: "interview_invitation",
    kind_label: "Interview invitation",
    confidence: 0.95,
    signals: ["subject: einladung zum vorstellungsgespräch"],
    req_id: "NR-2041",
    employer: "Nordlicht Robotics",
    role: "Machine Learning Engineer",
    job_id: 1,
    outcome: "moved",
    outcome_reason: "same email thread, same requisition id NR-2041",
    created_card: false,
    move: makeMove(),
    ...overrides,
  };
}

export function makeReviewItem(overrides: Partial<GmailReviewItem> = {}): GmailReviewItem {
  return {
    id: 1,
    status: "open",
    reason:
      "2 cards at this employer fit, and the message names no role or requisition id that tells them apart.",
    proposed_status: "interview",
    can_create_card: true,
    candidates: [
      {
        job_id: 5,
        title: "Platform Engineer",
        company: "Falkenberg Systems",
        status: "applied",
        score: 40,
        reasons: ["same employer"],
      },
      {
        job_id: 4,
        title: "Backend Engineer",
        company: "Falkenberg Systems",
        status: "applied",
        score: 40,
        reasons: ["same employer"],
      },
    ],
    message: makeEvidence({
      id: 10,
      message_id: "m021",
      thread_id: "t021",
      subject: "Ihre Bewerbung bei Falkenberg Systems",
      sender_domain: "falkenberg-systems.example",
      signals: ["body: zu einem ersten gespräch einladen"],
      req_id: null,
      employer: "Falkenberg Systems",
      role: null,
      job_id: null,
      outcome: "review",
      move: null,
    }),
    resolved_job_id: null,
    resolved_at: null,
    created_at: "2026-12-02T07:22:27Z",
    ...overrides,
  };
}

export function makePreviewRow(overrides: Partial<GmailPreviewRow> = {}): GmailPreviewRow {
  return {
    message_id: "m001",
    date: "2026-09-13T09:12:00Z",
    direction: "sent",
    sender_domain: "nordlicht-robotics.example",
    subject: "Bewerbung als Machine Learning Engineer (m/w/d) – Referenz NR-2041",
    kind: "application_sent",
    kind_label: "Application you sent",
    confidence: 0.95,
    proposed_action: "create_card",
    proposed_status: "applied",
    job_id: null,
    card_label: "Machine Learning Engineer — Nordlicht Robotics",
    reason: "A past application without a card: employer and role are named.",
    ...overrides,
  };
}

export function makePreview(overrides: Partial<GmailPreview> = {}): GmailPreview {
  const rows = overrides.rows ?? [makePreviewRow()];
  return {
    data_origin: "fixture",
    window_after: "2026-09-03",
    window_before: null,
    label_name: null,
    scanned: rows.length,
    already_imported: 0,
    complete: true,
    counts_by_kind: {},
    counts_by_action: {},
    rows,
    ...overrides,
  };
}

export function makeCard(overrides: Partial<JobCard> = {}): JobCard {
  return {
    id: 1,
    title: "Machine Learning Engineer",
    company: "Nordlicht Robotics",
    company_known: true,
    notes: "",
    stage: "not_started",
    status: "interview",
    status_source: "gmail",
    waiting_for_you: false,
    work_mode: "unknown",
    ...overrides,
  };
}

/** The board's answer with the given cards in one column each. */
export function makeBoard(cards: JobCard[]) {
  const statuses = [...new Set(cards.map((card) => card.status))];
  return {
    total: cards.length,
    columns: statuses.map((status) => ({
      status,
      label: status,
      cards: cards.filter((card) => card.status === status),
    })),
  };
}

/** An Inbox row: the interview invitation that moved card 1 (override for other kinds). */
export function makeUpdate(overrides: Partial<GmailUpdate> = {}): GmailUpdate {
  const message = makeEvidence();
  return {
    id: `message-${message.id}`,
    kind: "message",
    state: "board_updated",
    date: message.date,
    data_origin: "fixture",
    detected_type: "Interview invitation",
    message,
    job: {
      id: 1,
      title: "Machine Learning Engineer",
      company: "Nordlicht Robotics",
      company_domain: null,
      status: "interview",
      next_action: null,
      next_action_date: null,
    },
    review: null,
    alert: null,
    ...overrides,
  };
}

/** An Inbox row for the open review item (`makeReviewItem`). */
export function makeReviewUpdate(overrides: Partial<GmailUpdate> = {}): GmailUpdate {
  const review = makeReviewItem();
  return makeUpdate({
    id: `message-${review.message.id}`,
    state: "needs_review",
    date: review.message.date,
    message: review.message,
    job: null,
    review,
    ...overrides,
  });
}

/** An Inbox row for an imported LinkedIn job-alert email. */
export function makeAlertUpdate(overrides: Partial<GmailUpdate> = {}): GmailUpdate {
  return makeUpdate({
    id: "alert-3",
    kind: "alert",
    state: "job_alert",
    date: "2026-11-21T08:00:00Z",
    detected_type: "Job alert",
    message: null,
    job: null,
    alert: {
      import_id: 3,
      portal: "linkedin",
      portal_label: "LinkedIn",
      portal_domain: "linkedin.com",
      created: 2,
      updated: 1,
      skipped: 0,
      listing_count: 3,
      has_listing_ids: true,
    },
    ...overrides,
  });
}

/** One page of the Inbox with these rows. */
export function makeUpdates(items: GmailUpdate[], overrides: Partial<GmailUpdates> = {}) {
  return {
    items,
    next_cursor: null,
    counts: {
      all: items.length,
      review: items.filter((item) => item.state === "needs_review").length,
      alerts: items.filter((item) => item.kind === "alert").length,
    },
    gmail_account: null,
    ...overrides,
  } satisfies GmailUpdates;
}
