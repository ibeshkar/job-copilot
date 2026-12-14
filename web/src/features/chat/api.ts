// What: the chat page's calls to the API, its query keys and the types it uses.
// Why: one place that knows the endpoints. Every function throws an `ApiError`.
//      The approval answer carries the approval id and the decision and nothing else: the
//      server looks up what is waiting (for a download, the exact address). The client never
//      names a URL or a tool.
// Used by: src/features/chat/*.

import { api, toApiError, unwrap, type RunOut, type Schemas } from "@/lib/api";
import type { StartRunContext } from "@/hooks";

export type Thread = Schemas["ThreadOut"];
export type ThreadSummary = Schemas["ThreadSummary"];
export type ChatMessage = Schemas["ChatMessage"];
export type ToolUse = Schemas["ToolUseOut"];
export type PendingApproval = Schemas["PendingApprovalOut"];
export type PendingAction = Schemas["PendingActionOut"];
export type ChatConfig = Schemas["ChatConfig"];
export type ChatTool = Schemas["ToolOut"];
export type ApprovalDecision = Schemas["ApprovalDecision"];
export type JobDetail = Schemas["JobDetail"];
export type ChatApprovalState = Schemas["ChatApprovalState"];
export type SalaryCard = Schemas["SalaryCard"];
export type CompanyCard = Schemas["CompanyCard"];
export type AnswerFeedback = Schemas["AnswerFeedbackOut"];
export type Rating = AnswerFeedback["rating"];

/** The result of a chat run (untyped in the API schema; see app/api/routers/chat.py). */
export interface ChatTurnResult {
  thread_id: string;
  reply: string;
  tools_used: string[];
  awaiting_approval: boolean;
}

export const chatKeys = {
  config: ["chat", "config"] as const,
  tools: ["settings", "tools"] as const,
  threads: ["chat", "threads"] as const,
  thread: (threadId: string) => ["chat", "threads", threadId] as const,
  // Starts with the thread's key: invalidating the thread reads the approval again too.
  approval: (threadId: string) => ["chat", "threads", threadId, "approval"] as const,
  job: (jobId: number) => ["jobs", jobId] as const,
};

/** The run subject of a chat thread (app/services/chat_api.py `chat_subject`). */
export function chatSubject(threadId: string): string {
  return `chat:${threadId}`;
}

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchChatConfig(signal?: AbortSignal): Promise<ChatConfig> {
  return call(async () => unwrap(await api.GET("/api/v1/chat/config", { signal })));
}

export function fetchChatTools(signal?: AbortSignal): Promise<ChatTool[]> {
  return call(async () => unwrap(await api.GET("/api/v1/settings/tools", { signal })));
}

/** Saves which tool switches are on. The server answers with every switch as it now stands. */
export function saveChatTools(enabled: string[]): Promise<ChatTool[]> {
  return call(async () => unwrap(await api.PUT("/api/v1/settings/tools", { body: { enabled } })));
}

export function fetchThreads(signal?: AbortSignal): Promise<ThreadSummary[]> {
  return call(async () => unwrap(await api.GET("/api/v1/chat/threads", { signal })));
}

export function createThread(): Promise<ThreadSummary> {
  return call(async () => unwrap(await api.POST("/api/v1/chat/threads")));
}

export function fetchThread(threadId: string, signal?: AbortSignal): Promise<Thread> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/chat/threads/{thread_id}", {
        params: { path: { thread_id: threadId } },
        signal,
      }),
    ),
  );
}

/** What the copilot is waiting for the user's decision on (`pending` is null if nothing). */
export function fetchApproval(threadId: string, signal?: AbortSignal): Promise<ChatApprovalState> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/chat/threads/{thread_id}/approval", {
        params: { path: { thread_id: threadId } },
        signal,
      }),
    ),
  );
}

export function deleteThread(threadId: string): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/chat/threads/{thread_id}", {
      params: { path: { thread_id: threadId } },
    });
  });
}

/** Rates one answer (👍 / 👎 and an optional note); rating it again replaces the rating. */
export function rateAnswer(input: {
  threadId: string;
  messageId: string;
  rating: Rating;
  note?: string;
}): Promise<AnswerFeedback> {
  return call(async () =>
    unwrap(
      await api.POST("/api/v1/chat/threads/{thread_id}/messages/{message_id}/feedback", {
        params: { path: { thread_id: input.threadId, message_id: input.messageId } },
        body: { rating: input.rating, note: input.note ?? "" },
      }),
    ),
  );
}

/** Takes back the rating of one answer. */
export function clearRating(input: { threadId: string; messageId: string }): Promise<void> {
  return call(async () => {
    const { error } = await api.DELETE(
      "/api/v1/chat/threads/{thread_id}/messages/{message_id}/feedback",
      { params: { path: { thread_id: input.threadId, message_id: input.messageId } } },
    );
    if (error) throw error;
  });
}

/** The card a tracker change is about, to show "from → to" (the user's own job, by id). */
export function fetchJob(jobId: number, signal?: AbortSignal): Promise<JobDetail> {
  return call(async () =>
    unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } }, signal })),
  );
}

// ---------------------------------------------------------------- runs

export interface SendMessageInput {
  threadId: string;
  text: string;
  /** The tool switches for this turn (names). Left out: the user's saved switches. */
  tools?: string[];
}

export async function startMessage(
  input: SendMessageInput,
  context: StartRunContext,
): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/chat/threads/{thread_id}/messages", {
      params: { path: { thread_id: input.threadId }, header: context.headers },
      body: { text: input.text, tools: input.tools },
    }),
  );
}

/**
 * The body of an approval answer. Built here, from two values only, so nothing else (a URL, a
 * tool name, arguments) can travel with a decision.
 */
export function approvalDecisionBody(
  approvalId: string,
  decision: ApprovalDecision["decision"],
): ApprovalDecision {
  return { approval_id: approvalId, decision };
}

export async function startApprovalDecision(
  input: { threadId: string; approvalId: string; decision: ApprovalDecision["decision"] },
  context: StartRunContext,
): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/chat/threads/{thread_id}/approval", {
      params: { path: { thread_id: input.threadId }, header: context.headers },
      body: approvalDecisionBody(input.approvalId, input.decision),
    }),
  );
}

export async function startRetry(
  input: { threadId: string },
  context: StartRunContext,
): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/chat/threads/{thread_id}/retry", {
      params: { path: { thread_id: input.threadId }, header: context.headers },
    }),
  );
}
