// What: short names for the generated API schema types, and the narrowed `Run` type.
// Why: `components["schemas"]["RunOut"]` everywhere is noise. Add an alias here when a new
//      schema is used by more than one file.

import type { components } from "./schema";

export type Schemas = components["schemas"];

export type AuthStatus = Schemas["AuthStatus"];
export type UserOut = Schemas["UserOut"];
export type RunOut = Schemas["RunOut"];
export type ErrorDetail = Schemas["ErrorDetail"];

export const RUN_STATUSES = ["queued", "running", "succeeded", "failed", "interrupted"] as const;
export type RunStatus = (typeof RUN_STATUSES)[number];

/** A background run with its status narrowed and its result typed by the caller. */
export interface Run<TResult = unknown> extends Omit<RunOut, "status" | "result"> {
  status: RunStatus;
  result: TResult | null;
}

export function isRunStatus(value: unknown): value is RunStatus {
  return typeof value === "string" && (RUN_STATUSES as readonly string[]).includes(value);
}

/** True while the server is still working on the run (keep polling). */
export function isRunActive(run: Pick<Run, "status"> | null | undefined): boolean {
  return run?.status === "queued" || run?.status === "running";
}

/**
 * Narrows an API `RunOut`. A status this client does not know is shown as a failure that can
 * be retried, rather than polled forever.
 */
export function toRun<TResult = unknown>(raw: RunOut): Run<TResult> {
  const known = isRunStatus(raw.status);
  return {
    ...raw,
    status: known ? (raw.status as RunStatus) : "failed",
    result: (raw.result ?? null) as TResult | null,
    error_message: known
      ? raw.error_message
      : (raw.error_message ?? "This action ended in a state the app doesn't know."),
    retryable: known ? raw.retryable : true,
  };
}
