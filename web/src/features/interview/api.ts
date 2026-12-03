// What: the interview practice page's calls to the API, its query keys and types.
// Why: one place that knows the endpoints. Every step that calls the model (start, answer,
//      end, retry) is a run: it answers at once with a `RunOut` and is followed by polling.
//      Reads throw an `ApiError`.
// Used by: src/features/interview/*.

import type { StartRunContext } from "@/hooks";
import { api, toApiError, unwrap, type RunOut, type Schemas } from "@/lib/api";

export type Interview = Schemas["InterviewOut"];
export type InterviewTurn = Schemas["InterviewTurn"];
export type InterviewQuestion = Schemas["InterviewQuestion"];
export type AnswerFeedback = Schemas["AnswerFeedback"];
export type InterviewSummary = Schemas["InterviewSummary"];
export type SavedInterviewSummary = Schemas["SavedInterviewSummary"];
export type SavedInterview = Schemas["SavedInterviewOut"];
export type InterviewOverview = Schemas["InterviewOverviewOut"];
export type JobDetail = Schemas["JobDetail"];

/** The result of an interview run (untyped in the API schema; app/services/workspace.py). */
export interface InterviewStepResult {
  ok: boolean;
  job_id: number;
  stage: string;
  message?: string;
  code?: string;
  retryable?: boolean;
}

export const interviewKeys = {
  interview: (jobId: number) => ["jobs", jobId, "interview"] as const,
  session: (jobId: number, sessionId: number) =>
    ["jobs", jobId, "interview", "sessions", sessionId] as const,
  overview: ["interview", "sessions"] as const,
  job: (jobId: number) => ["jobs", jobId] as const,
};

/** The run subject of a job's interview (app/services/interview_sessions.py). */
export function interviewSubject(jobId: number): string {
  return `job:${jobId}:interview`;
}

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchInterview(jobId: number, signal?: AbortSignal): Promise<Interview> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/jobs/{job_id}/interview", {
        params: { path: { job_id: jobId } },
        signal,
      }),
    ),
  );
}

export function fetchSavedInterview(
  jobId: number,
  sessionId: number,
  signal?: AbortSignal,
): Promise<SavedInterview> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/jobs/{job_id}/interview/sessions/{session_id}", {
        params: { path: { job_id: jobId, session_id: sessionId } },
        signal,
      }),
    ),
  );
}

export function fetchInterviewOverview(signal?: AbortSignal): Promise<InterviewOverview[]> {
  return call(async () => unwrap(await api.GET("/api/v1/interview/sessions", { signal })));
}

export function fetchJob(jobId: number, signal?: AbortSignal): Promise<JobDetail> {
  return call(async () =>
    unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } }, signal })),
  );
}

export function rateInterview(jobId: number, rating: 1 | -1): Promise<void> {
  return call(async () => {
    await api.POST("/api/v1/jobs/{job_id}/interview/rating", {
      params: { path: { job_id: jobId } },
      body: { rating },
    });
  });
}

// ---------------------------------------------------------------- runs

export async function startInterview(jobId: number, context: StartRunContext): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/jobs/{job_id}/interview/start", {
      params: { path: { job_id: jobId }, header: context.headers },
    }),
  );
}

export interface AnswerInput {
  jobId: number;
  text: string;
  /** The number of the question on screen: an answer to another question is refused. */
  questionNumber: number;
}

export async function submitAnswer(input: AnswerInput, context: StartRunContext): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/jobs/{job_id}/interview/answer", {
      params: { path: { job_id: input.jobId }, header: context.headers },
      body: { text: input.text, question_number: input.questionNumber },
    }),
  );
}

export async function endInterview(jobId: number, context: StartRunContext): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/jobs/{job_id}/interview/end", {
      params: { path: { job_id: jobId }, header: context.headers },
    }),
  );
}

export async function retryInterview(jobId: number, context: StartRunContext): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/jobs/{job_id}/interview/retry", {
      params: { path: { job_id: jobId }, header: context.headers },
    }),
  );
}
