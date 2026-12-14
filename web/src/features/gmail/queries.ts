// What: every call the Gmail page makes, as TanStack Query hooks on the shared typed client.
// Why: one place for the query keys and for what must be refreshed after each change. The
//      board's cards are read (never written) here to name the cards a message belongs to.
// Used by: the components in this folder.

"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import { api, toApiError, unwrap, type ApiError } from "@/lib/api";

import type {
  Board,
  GmailConsentInfo,
  GmailDeleteData,
  GmailDisconnect,
  GmailEvidenceList,
  GmailFixtureState,
  GmailInterviewDecision,
  GmailLabel,
  GmailOAuthStart,
  GmailPreviewState,
  GmailReviewItem,
  GmailReviewList,
  GmailReviewResolution,
  GmailStatus,
  GmailSyncState,
  GmailUndo,
  GmailUpdates,
  SyncWindow,
} from "./types";
import type { InboxTab } from "./inbox";

export const gmailKeys = {
  all: ["gmail"] as const,
  status: ["gmail", "status"] as const,
  consent: (window: SyncWindow) =>
    ["gmail", "consent-info", window.after || "default", window.before || "open"] as const,
  labels: ["gmail", "labels"] as const,
  preview: ["gmail", "preview"] as const,
  latestSync: ["gmail", "sync", "latest"] as const,
  review: ["gmail", "review"] as const,
  evidence: ["gmail", "evidence"] as const,
  updates: (tab: InboxTab) => ["gmail", "updates", tab] as const,
};

/** Rows per Inbox page; more load with "Show more". */
export const UPDATES_PAGE_SIZE = 50;

/** The board's cards (owned by the board page; read here to name cards). */
export const boardKey = ["jobs", "board"] as const;

/** The most kept messages the timeline asks for (the API's maximum page). */
export const EVIDENCE_LIMIT = 200;

/** While a sync runs somewhere (this tab, another tab, the background), ask again this often. */
export const STATUS_POLL_WHILE_SYNCING_MS = 3000;

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Runs one API call; a failure is always thrown as an `ApiError`. */
async function call<T>(request: () => Promise<Result<T>>): Promise<T> {
  try {
    return unwrap(await request());
  } catch (error) {
    throw toApiError(error);
  }
}

function windowBody(window: SyncWindow) {
  return { window_after: window.after || null, window_before: window.before || null };
}

/** Everything a change to the mailbox can affect: the Gmail page's data and the board. */
export function refreshGmail(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: gmailKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["jobs"] });
}

// ---------------------------------------------------------------- reads

export function useGmailStatus() {
  return useQuery<GmailStatus, ApiError>({
    queryKey: gmailKeys.status,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/gmail/status", { signal })),
    refetchInterval: (query) => (query.state.data?.syncing ? STATUS_POLL_WHILE_SYNCING_MS : false),
  });
}

/** The explanation for the chosen period. The previous answer stays while the next loads. */
export function useConsentInfo(window: SyncWindow, enabled = true) {
  return useQuery<GmailConsentInfo, ApiError>({
    queryKey: gmailKeys.consent(window),
    enabled,
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/gmail/consent-info", {
          params: {
            query: {
              window_after: window.after || undefined,
              window_before: window.before || undefined,
            },
          },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
}

export function useGmailLabels(enabled: boolean) {
  return useQuery<GmailLabel[], ApiError>({
    queryKey: gmailKeys.labels,
    enabled,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/gmail/labels", { signal })),
    staleTime: 5 * 60_000,
  });
}

/** The stored preview (and its run), so reopening the page does not run it again. */
export function useStoredPreview(enabled: boolean) {
  return useQuery<GmailPreviewState, ApiError>({
    queryKey: gmailKeys.preview,
    enabled,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/gmail/preview", { signal })),
  });
}

/** The latest import or sync run and what it did. */
export function useLatestSync(enabled: boolean) {
  return useQuery<GmailSyncState, ApiError>({
    queryKey: gmailKeys.latestSync,
    enabled,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/gmail/sync/latest", { signal })),
  });
}

export function useReviewQueue(enabled: boolean) {
  return useQuery<GmailReviewList, ApiError>({
    queryKey: gmailKeys.review,
    enabled,
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/gmail/review", { params: { query: { status: "open" } }, signal }),
      ),
  });
}

export function useGmailEvidence(enabled: boolean) {
  return useQuery<GmailEvidenceList, ApiError>({
    queryKey: gmailKeys.evidence,
    enabled,
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/gmail/evidence", {
          params: { query: { limit: EVIDENCE_LIMIT } },
          signal,
        }),
      ),
  });
}

/** The Inbox list of one tab, page by page (newest first). */
export function useGmailUpdates(tab: InboxTab, enabled: boolean) {
  return useInfiniteQuery<GmailUpdates, ApiError>({
    queryKey: gmailKeys.updates(tab),
    enabled,
    initialPageParam: null,
    queryFn: ({ signal, pageParam }) =>
      call(() =>
        api.GET("/api/v1/gmail/updates", {
          params: {
            query: {
              tab,
              cursor: (pageParam as string | null) ?? undefined,
              limit: UPDATES_PAGE_SIZE,
            },
          },
          signal,
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useBoardCards(enabled: boolean) {
  return useQuery<Board, ApiError>({
    queryKey: boardKey,
    enabled,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/jobs/board", { signal })),
  });
}

// ---------------------------------------------------------------- changes

/** Offline mode: connect the built-in sample mailbox. */
export function useConnectFixture() {
  const queryClient = useQueryClient();
  return useMutation<GmailStatus, ApiError, SyncWindow>({
    mutationFn: (window) =>
      call(() =>
        api.POST("/api/v1/gmail/fixture/connect", {
          body: { ...windowBody(window), consent_acknowledged: true },
        }),
      ),
    onSuccess: (status) => {
      queryClient.setQueryData(gmailKeys.status, status);
      refreshGmail(queryClient);
    },
  });
}

/** Begin the Google sign-in; the answer carries the address to open in this tab. */
export function useStartOAuth() {
  return useMutation<GmailOAuthStart, ApiError, SyncWindow>({
    mutationFn: (window) =>
      call(() =>
        api.POST("/api/v1/gmail/oauth/start", {
          body: { ...windowBody(window), consent_acknowledged: true },
        }),
      ),
  });
}

export interface WindowChange extends SyncWindow {
  labelId: string | null;
  createCards?: boolean;
}

export function useSetWindow() {
  const queryClient = useQueryClient();
  return useMutation<GmailStatus, ApiError, WindowChange>({
    mutationFn: (change) =>
      call(() =>
        api.PUT("/api/v1/gmail/window", {
          body: {
            ...windowBody(change),
            label_id: change.labelId,
            create_cards: change.createCards ?? null,
          },
        }),
      ),
    onSuccess: (status) => queryClient.setQueryData(gmailKeys.status, status),
  });
}

export type ReviewDecision =
  | { kind: "link"; itemId: number; jobId: number }
  | { kind: "create"; itemId: number; title: string; company: string };

export function useAcceptReview() {
  const queryClient = useQueryClient();
  return useMutation<GmailReviewResolution, ApiError, ReviewDecision>({
    mutationFn: (decision) =>
      call(() =>
        api.POST("/api/v1/gmail/review/{item_id}/accept", {
          params: { path: { item_id: decision.itemId } },
          body:
            decision.kind === "link"
              ? { job_id: decision.jobId, create_card: false, title: "", company: "" }
              : { create_card: true, title: decision.title, company: decision.company },
        }),
      ),
    onSettled: () => refreshGmail(queryClient),
  });
}

export function useRejectReview() {
  const queryClient = useQueryClient();
  return useMutation<GmailReviewItem, ApiError, number>({
    mutationFn: (itemId) =>
      call(() =>
        api.POST("/api/v1/gmail/review/{item_id}/reject", {
          params: { path: { item_id: itemId } },
        }),
      ),
    onSettled: () => refreshGmail(queryClient),
  });
}

export function useUndoMove() {
  const queryClient = useQueryClient();
  return useMutation<GmailUndo, ApiError, number>({
    mutationFn: (eventId) =>
      call(() =>
        api.POST("/api/v1/gmail/events/{event_id}/undo", {
          params: { path: { event_id: eventId } },
        }),
      ),
    onSettled: () => refreshGmail(queryClient),
  });
}

/** Confirm the proposed interview time (it becomes the card's next action) or dismiss it. */
export function useInterviewDecision() {
  const queryClient = useQueryClient();
  return useMutation<GmailInterviewDecision, ApiError, { evidenceId: number; confirm: boolean }>({
    mutationFn: ({ evidenceId, confirm }) =>
      call(() =>
        confirm
          ? api.POST("/api/v1/gmail/evidence/{evidence_id}/interview/confirm", {
              params: { path: { evidence_id: evidenceId } },
            })
          : api.POST("/api/v1/gmail/evidence/{evidence_id}/interview/dismiss", {
              params: { path: { evidence_id: evidenceId } },
            }),
      ),
    onSettled: () => refreshGmail(queryClient),
  });
}

export interface DisconnectOptions {
  deleteImportedData: boolean;
  deleteCreatedCards: boolean;
}

export function useDisconnect() {
  const queryClient = useQueryClient();
  return useMutation<GmailDisconnect, ApiError, DisconnectOptions>({
    mutationFn: (options) =>
      call(() =>
        api.POST("/api/v1/gmail/disconnect", {
          body: {
            delete_imported_data: options.deleteImportedData,
            delete_created_cards: options.deleteImportedData && options.deleteCreatedCards,
          },
        }),
      ),
    onSuccess: (result) => {
      queryClient.setQueryData(gmailKeys.status, result.status);
      refreshGmail(queryClient);
    },
  });
}

export function useDeleteImportedData() {
  const queryClient = useQueryClient();
  return useMutation<GmailDeleteData, ApiError, { deleteCreatedCards: boolean }>({
    mutationFn: ({ deleteCreatedCards }) =>
      call(() =>
        api.DELETE("/api/v1/gmail/data", {
          params: { query: { delete_created_cards: deleteCreatedCards } },
        }),
      ),
    onSuccess: (result) => {
      queryClient.setQueryData(gmailKeys.status, result.status);
      refreshGmail(queryClient);
    },
  });
}

/** Offline demo: let the next batch of sample emails arrive. */
export function useAdvanceFixture() {
  const queryClient = useQueryClient();
  return useMutation<GmailFixtureState, ApiError, void>({
    mutationFn: () => call(() => api.POST("/api/v1/gmail/fixture/advance")),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: gmailKeys.status }),
  });
}
