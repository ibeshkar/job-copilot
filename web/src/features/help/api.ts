// What: the help page's calls (what the help bot can do, ask it a question) and the
//       conversation kept in this browser.
// Why: the server keeps no help history: earlier questions are sent along with each new one,
//      and only the last few are used. The conversation is stored per user in this browser
//      and removed on sign-out, so a refresh does not lose the answers.
// Used by: HelpView.tsx.

import type { StartRunContext } from "@/hooks";
import { api, toApiError, unwrap, type RunOut, type Schemas } from "@/lib/api";

export type HelpInfo = Schemas["HelpInfo"];
export type HelpExchangeIn = Schemas["HelpExchange"];

/** The result of a help run (untyped in the API schema; see app/api/routers/help.py). */
export interface HelpResult {
  ok?: boolean;
  answer?: string;
  sections?: string[];
  covered_by_guide?: boolean;
}

export interface HelpExchange {
  question: string;
  answer: string;
  /** Headings of the user guide the answer is based on. */
  sections: string[];
  coveredByGuide: boolean;
  runId: string;
}

export interface HelpConversation {
  exchanges: HelpExchange[];
  /** The question whose run has not delivered an answer yet. */
  pending: { runId: string; question: string } | null;
}

export const EMPTY_CONVERSATION: HelpConversation = { exchanges: [], pending: null };

/** Limits of `HelpExchange` in the request (app/api/routers/help.py). */
const MAX_HISTORY_QUESTION = 4_000;
const MAX_HISTORY_ANSWER = 8_000;

export const helpKeys = { info: ["help", "info"] as const };

export function helpSubject(userId: number | string): string {
  return `help:${userId}`;
}

export async function fetchHelpInfo(signal?: AbortSignal): Promise<HelpInfo> {
  try {
    return unwrap(await api.GET("/api/v1/help", { signal }));
  } catch (error) {
    throw toApiError(error);
  }
}

/** The earlier exchanges to send with a new question: the newest `turns`, within the limits. */
export function historyFor(conversation: HelpConversation, turns: number): HelpExchangeIn[] {
  if (turns <= 0) return [];
  return conversation.exchanges.slice(-turns).map((exchange) => ({
    question: exchange.question.slice(0, MAX_HISTORY_QUESTION),
    answer: exchange.answer.slice(0, MAX_HISTORY_ANSWER),
  }));
}

/** Starts the help run. `useStartRun` normalises a thrown error. */
export async function askHelp(
  question: string,
  history: HelpExchangeIn[],
  context: StartRunContext,
): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/help/ask", {
      params: { header: context.headers },
      body: { question, history },
    }),
  );
}

/** Reads a stored conversation; anything unreadable is an empty one. */
export function parseConversation(raw: string | null): HelpConversation {
  if (!raw) return EMPTY_CONVERSATION;
  try {
    const parsed = JSON.parse(raw) as Partial<HelpConversation> | null;
    if (!parsed || !Array.isArray(parsed.exchanges)) return EMPTY_CONVERSATION;
    const exchanges = parsed.exchanges.filter(
      (item): item is HelpExchange =>
        typeof item?.question === "string" &&
        typeof item.answer === "string" &&
        typeof item.runId === "string",
    );
    const pending =
      parsed.pending &&
      typeof parsed.pending.runId === "string" &&
      typeof parsed.pending.question === "string"
        ? parsed.pending
        : null;
    return {
      exchanges: exchanges.map((item) => ({
        ...item,
        sections: Array.isArray(item.sections) ? item.sections.map(String) : [],
        coveredByGuide: item.coveredByGuide !== false,
      })),
      pending,
    };
  } catch {
    return EMPTY_CONVERSATION;
  }
}

/** The conversation after the pending question's run delivered `result`. */
export function withAnswer(
  conversation: HelpConversation,
  runId: string,
  result: HelpResult | null,
): HelpConversation {
  const pending = conversation.pending;
  if (!pending || pending.runId !== runId) return conversation;
  if (conversation.exchanges.some((exchange) => exchange.runId === runId)) {
    return { ...conversation, pending: null };
  }
  return {
    exchanges: [
      ...conversation.exchanges,
      {
        question: pending.question,
        answer: result?.answer?.trim() || "The help bot sent an empty answer. Please ask again.",
        sections: result?.sections ?? [],
        coveredByGuide: result?.covered_by_guide !== false,
        runId,
      },
    ],
    pending: null,
  };
}
