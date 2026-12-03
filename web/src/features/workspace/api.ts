// What: the job workspace's reads and writes, through the shared typed client.
// Why: one place names the query keys (so a finished run or a saved revision refreshes every
//      part of the page that shows it) and turns every failure into an `ApiError`.
// Used by: the components in this folder.

"use client";

import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api, toApiError, unwrap, type ApiError, type Schemas } from "@/lib/api";

import type {
  BoardEvent,
  CompanyState,
  DraftRevision,
  JobDetail,
  Rating,
  SalaryState,
  Snapshot,
} from "./types";

/** Everything about one job starts with ["jobs", id]: invalidating that refreshes the page. */
export const workspaceKeys = {
  all: (jobId: number) => ["jobs", jobId] as const,
  job: (jobId: number) => ["jobs", jobId, "detail"] as const,
  workflow: (jobId: number) => ["jobs", jobId, "workflow"] as const,
  drafts: (jobId: number) => ["jobs", jobId, "drafts"] as const,
  ratings: (jobId: number) => ["jobs", jobId, "ratings"] as const,
  company: (jobId: number) => ["jobs", jobId, "company"] as const,
  salary: (jobId: number) => ["jobs", jobId, "salary"] as const,
  history: (jobId: number) => ["jobs", jobId, "history"] as const,
  onboarding: ["profile", "onboarding"] as const,
};

/** The run subjects the API uses for this job (app/services/workspace_views.py, workflow.py). */
export const runSubjects = {
  workflow: (jobId: number) => `job:${jobId}`,
  learn: (jobId: number) => `job:${jobId}:learn`,
  company: (jobId: number) => `job:${jobId}:company`,
  salary: (jobId: number) => `job:${jobId}:salary`,
};

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Runs one API call; a failure of any kind is thrown as an `ApiError`. */
export async function call<T>(request: () => Promise<Result<T>>): Promise<T> {
  try {
    return unwrap(await request());
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchWorkflow(jobId: number, signal?: AbortSignal): Promise<Snapshot> {
  return call(() =>
    api.GET("/api/v1/jobs/{job_id}/workflow", { params: { path: { job_id: jobId } }, signal }),
  );
}

/** The snapshot the whole page is drawn from. Reading it never costs anything. */
export function useWorkflowQuery(jobId: number) {
  return useQuery<Snapshot, ApiError>({
    queryKey: workspaceKeys.workflow(jobId),
    queryFn: ({ signal }) => fetchWorkflow(jobId, signal),
  });
}

export function useJobQuery(jobId: number) {
  return useQuery<JobDetail, ApiError>({
    queryKey: workspaceKeys.job(jobId),
    queryFn: ({ signal }) =>
      call(() => api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } }, signal })),
  });
}

export function useDraftsQuery(jobId: number, enabled = true) {
  return useQuery<DraftRevision[], ApiError>({
    queryKey: workspaceKeys.drafts(jobId),
    enabled,
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/jobs/{job_id}/drafts", { params: { path: { job_id: jobId } }, signal }),
      ),
  });
}

export function useRatingsQuery(jobId: number, enabled = true) {
  return useQuery<Rating[], ApiError>({
    queryKey: workspaceKeys.ratings(jobId),
    enabled,
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/jobs/{job_id}/ratings", { params: { path: { job_id: jobId } }, signal }),
      ),
  });
}

export function useCompanyQuery(jobId: number) {
  return useQuery<CompanyState, ApiError>({
    queryKey: workspaceKeys.company(jobId),
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/jobs/{job_id}/company", { params: { path: { job_id: jobId } }, signal }),
      ),
  });
}

export function useSalaryQuery(jobId: number) {
  return useQuery<SalaryState, ApiError>({
    queryKey: workspaceKeys.salary(jobId),
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/jobs/{job_id}/salary", { params: { path: { job_id: jobId } }, signal }),
      ),
  });
}

export function useHistoryQuery(jobId: number) {
  return useQuery<BoardEvent[], ApiError>({
    queryKey: workspaceKeys.history(jobId),
    queryFn: ({ signal }) =>
      call(() =>
        api.GET("/api/v1/jobs/{job_id}/history", { params: { path: { job_id: jobId } }, signal }),
      ),
  });
}

/** Is the profile and at least one document there? The fit check needs both. */
export function useOnboardingQuery(enabled = true) {
  return useQuery<Schemas["OnboardingStatus"], ApiError>({
    queryKey: workspaceKeys.onboarding,
    enabled,
    queryFn: ({ signal }) => call(() => api.GET("/api/v1/profile/onboarding", { signal })),
  });
}

export function invalidateJob(queryClient: QueryClient, jobId: number): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: workspaceKeys.all(jobId) });
}

/** Refreshes everything the page shows about the job (after a run, a save, an approval). */
export function useRefreshJob(jobId: number): () => void {
  const queryClient = useQueryClient();
  return useCallback(() => {
    void invalidateJob(queryClient, jobId);
  }, [queryClient, jobId]);
}
