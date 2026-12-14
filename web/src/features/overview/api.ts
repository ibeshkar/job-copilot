// What: the Overview page's reads (the counts and the activity feed) and its query keys.
// Why: one place that knows GET /insights/overview and GET /insights/activity. Both are
//      derived on the server from stored data for the signed-in user (app/services/overview.py).
// Used by: src/features/overview/*.

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";

export type Overview = Schemas["OverviewOut"];
export type ActivityItem = Schemas["ActivityItemOut"];
export type SavedSearchCount = Schemas["SavedSearchCountOut"];

export const overviewKeys = {
  all: ["insights", "overview"] as const,
  counts: ["insights", "overview", "counts"] as const,
  activity: ["insights", "overview", "activity"] as const,
};

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchOverview(signal?: AbortSignal): Promise<Overview> {
  return call(async () => unwrap(await api.GET("/api/v1/insights/overview", { signal })));
}

export function fetchActivity(limit = 60, signal?: AbortSignal): Promise<ActivityItem[]> {
  return call(async () =>
    unwrap(await api.GET("/api/v1/insights/activity", { params: { query: { limit } }, signal })),
  );
}
