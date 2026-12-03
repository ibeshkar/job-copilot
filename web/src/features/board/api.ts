// What: the board's calls to the API (cards, add, move, undo, history, edit, delete, "I
//       applied"), their query keys and types.
// Why: one place that knows these endpoints. Every function throws an `ApiError`.
// Used by: src/features/board/*, src/features/onboarding/* (the first job).

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";
import type { BoardStage } from "@/theme";

export type Board = Schemas["Board"];
export type BoardColumn = Schemas["BoardColumn"];
export type JobCard = Schemas["JobCard"];
export type JobDetail = Schemas["JobDetail"];
export type JobCreate = Schemas["JobCreate"];
export type JobUpdate = Schemas["JobUpdate"];
export type JobUpdated = Schemas["JobUpdated"];
export type Transition = Schemas["TransitionOut"];
export type BoardEvent = Schemas["BoardEventOut"];
export type SampleJob = Schemas["SampleJob"];
export type DraftRevision = Schemas["DraftRevision"];

export const boardKeys = {
  board: ["jobs", "board"] as const,
  samples: ["jobs", "samples"] as const,
  job: (jobId: number) => ["jobs", jobId] as const,
  detail: (jobId: number) => ["jobs", jobId, "detail"] as const,
  history: (jobId: number) => ["jobs", jobId, "history"] as const,
  drafts: (jobId: number) => ["jobs", jobId, "drafts"] as const,
};

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchBoard(signal?: AbortSignal): Promise<Board> {
  return call(async () => unwrap(await api.GET("/api/v1/jobs/board", { signal })));
}

export function fetchSampleJobs(signal?: AbortSignal): Promise<SampleJob[]> {
  return call(async () => unwrap(await api.GET("/api/v1/jobs/samples", { signal })));
}

/** Adds a card. No model call and no download happen here. */
export function createJob(body: JobCreate): Promise<JobDetail> {
  return call(async () => unwrap(await api.POST("/api/v1/jobs", { body })));
}

export function fetchJob(jobId: number, signal?: AbortSignal): Promise<JobDetail> {
  return call(async () =>
    unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } }, signal })),
  );
}

export function updateJob(jobId: number, body: JobUpdate): Promise<JobUpdated> {
  return call(async () =>
    unwrap(await api.PATCH("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } }, body })),
  );
}

export function deleteJob(jobId: number): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } } });
  });
}

export function moveJob(jobId: number, status: BoardStage): Promise<Transition> {
  return call(async () =>
    unwrap(
      await api.POST("/api/v1/jobs/{job_id}/move", {
        params: { path: { job_id: jobId } },
        body: { status },
      }),
    ),
  );
}

export function undoMove(jobId: number, eventId: number): Promise<Transition> {
  return call(async () =>
    unwrap(
      await api.POST("/api/v1/jobs/{job_id}/history/{event_id}/undo", {
        params: { path: { job_id: jobId, event_id: eventId } },
      }),
    ),
  );
}

export function fetchHistory(jobId: number, signal?: AbortSignal): Promise<BoardEvent[]> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/jobs/{job_id}/history", {
        params: { path: { job_id: jobId } },
        signal,
      }),
    ),
  );
}

export function fetchDrafts(jobId: number, signal?: AbortSignal): Promise<DraftRevision[]> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/jobs/{job_id}/drafts", {
        params: { path: { job_id: jobId } },
        signal,
      }),
    ),
  );
}

/** "I applied with this letter": the revision must be the approved, newest one (else 409). */
export function markApplied(jobId: number, revisionId: string): Promise<Transition> {
  return call(async () =>
    unwrap(
      await api.POST("/api/v1/jobs/{job_id}/apply", {
        params: { path: { job_id: jobId } },
        body: { revision_id: revisionId },
      }),
    ),
  );
}
