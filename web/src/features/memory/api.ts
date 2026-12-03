// What: the calls of "What I know about you": everything remembered, facts, writing rules
//       (with undo for learned ones), usage and cost, and "Delete all my data".
// Why: one place that knows these endpoints. Every function throws an `ApiError`.
// Used by: src/features/memory/*.

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";

export type Memory = Schemas["Memory"];
export type Fact = Schemas["FactOut"];
export type StyleRule = Schemas["StyleRuleOut"];
export type UsageSummary = Schemas["UsageSummary"];
export type UsageTotals = Schemas["UsageOut"];
export type ActionUsage = Schemas["ActionUsage"];
export type Metrics = Schemas["MetricsOut"];
export type DeleteAllResult = Schemas["DeleteAllOut"];

export const memoryKeys = {
  memory: ["insights", "memory"] as const,
  usage: (since: string | null) => ["insights", "usage", since ?? "all"] as const,
};

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchMemory(signal?: AbortSignal): Promise<Memory> {
  return call(async () => unwrap(await api.GET("/api/v1/insights/memory", { signal })));
}

export function updateFact(key: string, text: string): Promise<Fact> {
  return call(async () =>
    unwrap(
      await api.PATCH("/api/v1/insights/facts/{key}", {
        params: { path: { key } },
        body: { text },
      }),
    ),
  );
}

export function deleteFact(key: string): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/insights/facts/{key}", { params: { path: { key } } });
  });
}

export function addStyleRule(text: string): Promise<StyleRule> {
  return call(async () =>
    unwrap(await api.POST("/api/v1/insights/style-rules", { body: { text } })),
  );
}

export function updateStyleRule(key: string, text: string): Promise<StyleRule> {
  return call(async () =>
    unwrap(
      await api.PATCH("/api/v1/insights/style-rules/{key}", {
        params: { path: { key } },
        body: { text },
      }),
    ),
  );
}

export function deleteStyleRule(key: string): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/insights/style-rules/{key}", { params: { path: { key } } });
  });
}

/** Undoes a rule the app learned from an edit or from ratings: the rule is forgotten. */
export function undoLearnedRule(key: string): Promise<void> {
  return call(async () => {
    await api.POST("/api/v1/insights/style-rules/{key}/undo", { params: { path: { key } } });
  });
}

export function fetchUsage(since: string | null, signal?: AbortSignal): Promise<UsageSummary> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/insights/usage", {
        params: { query: since ? { since } : {} },
        signal,
      }),
    ),
  );
}

/** Deletes everything stored about the user. The server checks the confirmation word again. */
export function deleteAllData(confirm: string): Promise<DeleteAllResult> {
  return call(async () =>
    unwrap(await api.POST("/api/v1/insights/delete-all", { body: { confirm } })),
  );
}
