// What: the global search's read (GET /search) and its query keys.
// Why: one place that knows the endpoint. Results are the signed-in user's own rows, grouped
//      by type, each with the page that opens it (app/services/search.py).
// Used by: src/features/search/GlobalSearch.tsx.

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";

export type SearchResponse = Schemas["GlobalSearchOut"];
export type SearchGroup = Schemas["GlobalSearchGroupOut"];
export type SearchResult = Schemas["GlobalSearchResultOut"];
export type SearchResultType = SearchResult["type"];

/** The server refuses shorter queries; the palette doesn't ask for them. */
export const MIN_QUERY = 2;
export const MAX_QUERY = 100;

export const searchKeys = {
  all: ["search"] as const,
  query: (q: string) => ["search", q] as const,
};

export async function fetchSearch(q: string, signal?: AbortSignal): Promise<SearchResponse> {
  try {
    return unwrap(await api.GET("/api/v1/search", { params: { query: { q, limit: 5 } }, signal }));
  } catch (error) {
    throw toApiError(error);
  }
}
