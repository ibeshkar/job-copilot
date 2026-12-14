// What: every call the "ATS CV review" screen makes, as TanStack Query hooks.
// Why: one place for the endpoints, the query keys and which keys a change invalidates. All
//      requests go through the shared typed client; a failure is always an `ApiError`.
//      The ATS API starts no background runs: every call answers directly.

"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { api, saveDownload, toApiError, unwrap, uploadBody, type ApiError } from "@/lib/api";

import type {
  AtsRubric,
  CvDecision,
  CvDocument,
  CvExportFile,
  CvExportReport,
  CvFixture,
  CvJobLink,
  CvReview,
  CvRevision,
  CvRevisionSummary,
  CvSuggestion,
  CvTailoring,
  CvTailoringAnswer,
  JobCard,
} from "./types";

export const atsKeys = {
  all: ["ats"] as const,
  documents: ["ats", "documents"] as const,
  review: (documentId: number) => ["ats", "documents", documentId] as const,
  file: (documentId: number) => ["ats", "files", documentId] as const,
  revisions: (documentId: number) => ["ats", "documents", documentId, "revisions"] as const,
  tailoring: (documentId: number, jobId: number) =>
    ["ats", "documents", documentId, "tailoring", jobId] as const,
  revision: (revisionId: number) => ["ats", "revisions", revisionId] as const,
  exportReport: (revisionId: number) => ["ats", "revisions", revisionId, "export"] as const,
  fixtures: ["ats", "fixtures"] as const,
  rubric: ["ats", "rubric"] as const,
  jobs: ["ats", "board-jobs"] as const,
};

/** Runs a client call and makes sure whatever it throws is an `ApiError`. */
async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

/** After anything that changes a document: its review, its revisions and the list. */
function invalidateDocument(queryClient: QueryClient, documentId: number): Promise<unknown> {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: atsKeys.review(documentId) }),
    queryClient.invalidateQueries({ queryKey: atsKeys.documents, exact: true }),
  ]);
}

// ---------------------------------------------------------------- reads

export function useCvDocuments() {
  return useQuery<CvDocument[], ApiError>({
    queryKey: atsKeys.documents,
    queryFn: ({ signal }) =>
      call(async () => unwrap(await api.GET("/api/v1/ats/documents", { signal }))),
  });
}

export function useCvReview(documentId: number | null) {
  return useQuery<CvReview, ApiError>({
    queryKey: atsKeys.review(documentId ?? 0),
    enabled: documentId !== null,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/ats/documents/{document_id}", {
            params: { path: { document_id: documentId ?? 0 } },
            signal,
          }),
        ),
      ),
  });
}

/** The uploaded PDF itself, for the page preview. Never changes, so it is fetched once. */
export function useCvOriginalPdf(documentId: number, enabled: boolean) {
  return useQuery<ArrayBuffer, ApiError>({
    queryKey: atsKeys.file(documentId),
    enabled,
    staleTime: Infinity,
    retry: false,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/ats/documents/{document_id}/file", {
            params: { path: { document_id: documentId } },
            parseAs: "arrayBuffer",
            signal,
          }),
        ),
      ),
  });
}

export function useCvRevisions(documentId: number, enabled = true) {
  return useQuery<CvRevisionSummary[], ApiError>({
    queryKey: atsKeys.revisions(documentId),
    enabled,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/ats/documents/{document_id}/revisions", {
            params: { path: { document_id: documentId } },
            signal,
          }),
        ),
      ),
  });
}

/** One revision with its text. Revisions never change, so the answer stays fresh. */
export function useCvRevision(revisionId: number | null) {
  return useQuery<CvRevision, ApiError>({
    queryKey: atsKeys.revision(revisionId ?? 0),
    enabled: revisionId !== null,
    staleTime: 5 * 60_000,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/ats/revisions/{revision_id}", {
            params: { path: { revision_id: revisionId ?? 0 } },
            signal,
          }),
        ),
      ),
  });
}

/**
 * The stored verification report of an exported revision. Ask only when the revision is
 * known to have exported files (`CvRevisionSummaryOut.exported`): without them the API
 * answers 404.
 */
export function useCvExportReport(revisionId: number | null, enabled: boolean) {
  return useQuery<CvExportReport, ApiError>({
    queryKey: atsKeys.exportReport(revisionId ?? 0),
    enabled: enabled && revisionId !== null,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.GET("/api/v1/ats/revisions/{revision_id}/exports", {
            params: { path: { revision_id: revisionId ?? 0 } },
            signal,
          }),
        ),
      ),
  });
}

export function useCvFixtures(enabled: boolean) {
  return useQuery<CvFixture[], ApiError>({
    queryKey: atsKeys.fixtures,
    enabled,
    staleTime: 5 * 60_000,
    queryFn: ({ signal }) =>
      call(async () => unwrap(await api.GET("/api/v1/ats/fixtures", { signal }))),
  });
}

export function useAtsRubric(enabled = true) {
  return useQuery<AtsRubric, ApiError>({
    queryKey: atsKeys.rubric,
    enabled,
    staleTime: 5 * 60_000,
    queryFn: ({ signal }) =>
      call(async () => unwrap(await api.GET("/api/v1/ats/rubric", { signal }))),
  });
}

/** The user's board jobs (for tailoring and for linking a revision to a card). */
export function useBoardJobs(enabled = true) {
  return useQuery<JobCard[], ApiError>({
    queryKey: atsKeys.jobs,
    enabled,
    queryFn: ({ signal }) => call(async () => unwrap(await api.GET("/api/v1/jobs", { signal }))),
  });
}

/**
 * The comparison of the CV with one board job. The endpoint is a POST, but it adds nothing
 * to the CV and answers the same way every time (questions keep their answers), so it is
 * used as a read: it runs when the user picked a job and again after a refresh.
 */
export function useCvTailoring(documentId: number, jobId: number | null) {
  return useQuery<CvTailoring, ApiError>({
    queryKey: atsKeys.tailoring(documentId, jobId ?? 0),
    enabled: jobId !== null,
    queryFn: ({ signal }) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/documents/{document_id}/tailoring", {
            params: { path: { document_id: documentId } },
            body: { job_id: jobId ?? 0 },
            signal,
          }),
        ),
      ),
  });
}

// ---------------------------------------------------------------- changes

/** Upload a CV. The answer is the whole review; it is put in the cache for the next page. */
export function useUploadCv() {
  const queryClient = useQueryClient();
  return useMutation<CvReview, ApiError, File>({
    mutationFn: (file) =>
      call(async () =>
        unwrap(await api.POST("/api/v1/ats/documents", { ...uploadBody({ file }) })),
      ),
    onSuccess: (review) => {
      queryClient.setQueryData(atsKeys.review(review.document.id), review);
      void queryClient.invalidateQueries({ queryKey: atsKeys.documents, exact: true });
    },
  });
}

export function useReviewFixture() {
  const queryClient = useQueryClient();
  return useMutation<CvReview, ApiError, string>({
    mutationFn: (name) =>
      call(async () => unwrap(await api.POST("/api/v1/ats/fixtures/review", { body: { name } }))),
    onSuccess: (review) => {
      queryClient.setQueryData(atsKeys.review(review.document.id), review);
      void queryClient.invalidateQueries({ queryKey: atsKeys.documents, exact: true });
    },
  });
}

export function useDeleteCvDocument() {
  const queryClient = useQueryClient();
  return useMutation<void, ApiError, number>({
    mutationFn: (documentId) =>
      call(async () => {
        await api.DELETE("/api/v1/ats/documents/{document_id}", {
          params: { path: { document_id: documentId } },
        });
      }),
    onSuccess: (_data, documentId) => {
      queryClient.removeQueries({ queryKey: atsKeys.review(documentId) });
      return queryClient.invalidateQueries({ queryKey: atsKeys.documents, exact: true });
    },
  });
}

export interface DecisionInput {
  suggestionId: number;
  accept: boolean;
}

/** Accept or reject ONE edit. There is no "accept all": each edit is its own decision. */
export function useDecideSuggestion(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvDecision, ApiError, DecisionInput>({
    mutationFn: ({ suggestionId, accept }) =>
      call(async () =>
        unwrap(
          accept
            ? await api.POST("/api/v1/ats/suggestions/{suggestion_id}/accept", {
                params: { path: { suggestion_id: suggestionId } },
              })
            : await api.POST("/api/v1/ats/suggestions/{suggestion_id}/reject", {
                params: { path: { suggestion_id: suggestionId } },
              }),
        ),
      ),
    onSuccess: () => invalidateDocument(queryClient, documentId),
  });
}

export interface WordingInput {
  blockId: string;
  text: string;
}

/** The user's own wording for one line. 422 `invalid_input` lists facts not in the CV. */
export function useProposeWording(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvSuggestion, ApiError, WordingInput>({
    mutationFn: ({ blockId, text }) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/documents/{document_id}/suggestions", {
            params: { path: { document_id: documentId } },
            body: { block_id: blockId, text },
          }),
        ),
      ),
    onSuccess: () => invalidateDocument(queryClient, documentId),
  });
}

export interface AnswerInput {
  questionId: number;
  hasExperience: boolean;
  detail: string;
}

export function useAnswerTailoringQuestion(documentId: number, jobId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvTailoringAnswer, ApiError, AnswerInput>({
    mutationFn: ({ questionId, hasExperience, detail }) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/tailoring-questions/{question_id}/answer", {
            params: { path: { question_id: questionId } },
            body: { has_experience: hasExperience, detail },
          }),
        ),
      ),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: atsKeys.tailoring(documentId, jobId) }),
        invalidateDocument(queryClient, documentId),
      ]),
  });
}

export function useApproveRevision(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvRevision, ApiError, number>({
    mutationFn: (revisionId) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/revisions/{revision_id}/approve", {
            params: { path: { revision_id: revisionId } },
          }),
        ),
      ),
    onSuccess: () => invalidateDocument(queryClient, documentId),
  });
}

/** Export an approved revision. 409 `revision_not_approved` when it is not approved. */
export function useExportRevision(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvExportReport, ApiError, number>({
    mutationFn: (revisionId) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/revisions/{revision_id}/exports", {
            params: { path: { revision_id: revisionId } },
          }),
        ),
      ),
    onSuccess: (report) => {
      queryClient.setQueryData(atsKeys.exportReport(report.revision_id), report);
      return invalidateDocument(queryClient, documentId);
    },
    // The server's view of "approved" differs from this page's: load it again.
    onError: () => invalidateDocument(queryClient, documentId),
  });
}

/** Fetch one exported file and save it under the exact name the API gave it. */
export function useDownloadExport() {
  return useMutation<void, ApiError, { revisionId: number; file: CvExportFile }>({
    mutationFn: ({ revisionId, file }) =>
      call(async () => {
        saveDownload(
          await api.GET("/api/v1/ats/revisions/{revision_id}/exports/{file_type}", {
            params: { path: { revision_id: revisionId, file_type: file.file_type } },
            parseAs: "blob",
          }),
          file.file_name,
        );
      }),
  });
}

export function useLinkRevisionToJob(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvJobLink, ApiError, { revisionId: number; jobId: number }>({
    mutationFn: ({ revisionId, jobId }) =>
      call(async () =>
        unwrap(
          await api.POST("/api/v1/ats/revisions/{revision_id}/link", {
            params: { path: { revision_id: revisionId } },
            body: { job_id: jobId },
          }),
        ),
      ),
    onSuccess: () =>
      Promise.all([
        invalidateDocument(queryClient, documentId),
        queryClient.invalidateQueries({ queryKey: atsKeys.jobs }),
      ]),
  });
}

export function useUnlinkJob(documentId: number) {
  const queryClient = useQueryClient();
  return useMutation<CvJobLink, ApiError, number>({
    mutationFn: (jobId) =>
      call(async () =>
        unwrap(
          await api.DELETE("/api/v1/ats/jobs/{job_id}/link", {
            params: { path: { job_id: jobId } },
          }),
        ),
      ),
    onSuccess: () =>
      Promise.all([
        invalidateDocument(queryClient, documentId),
        queryClient.invalidateQueries({ queryKey: atsKeys.jobs }),
      ]),
  });
}
