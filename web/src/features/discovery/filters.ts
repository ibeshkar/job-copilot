// What: the filters of the stored-listings view, and how the Jobs page reads them from its
//       address (`/jobs?view=saved&provider=linkedin`, `&alert=12` for one alert email).
// Why: a plain module (no "use client"): the page's server component parses the query string
//      with it, and the client views use the same types.
// Used by: api.ts, SavedListingsView.tsx, src/app/(app)/jobs/page.tsx.

import type { SourceKind } from "./types";

export interface ListingFilters {
  sourceKind: SourceKind | "";
  provider: string;
  dataOrigin: "live" | "fixture" | "";
  /** "yes" = on the board, "no" = not on it, "" = both. */
  saved: "yes" | "no" | "";
  q: string;
  /** One imported job-alert email's listings (its import id), from the Inbox; "" = any. */
  alertImport: string;
}

export const NO_FILTERS: ListingFilters = {
  sourceKind: "",
  provider: "",
  dataOrigin: "",
  saved: "",
  q: "",
  alertImport: "",
};

export type JobsViewName = "search" | "saved";

export const SOURCE_KINDS = ["live_search", "imported_alert", "manual_entry"] as const;
export const PROVIDERS = [
  "arbeitnow",
  "greenhouse",
  "linkedin",
  "stepstone",
  "xing",
  "manual",
] as const;

type QueryValue = string | string[] | undefined;

function one(value: QueryValue): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

function among<T extends string>(value: string, allowed: readonly T[]): T | "" {
  return (allowed as readonly string[]).includes(value) ? (value as T) : "";
}

/** Reads the Jobs page's query string. Anything it does not know is ignored. */
export function parseJobsQuery(query: Record<string, QueryValue>): {
  view: JobsViewName;
  filters: ListingFilters;
} {
  return {
    view: one(query.view) === "saved" ? "saved" : "search",
    filters: {
      ...NO_FILTERS,
      sourceKind: among(one(query.source_kind), SOURCE_KINDS),
      provider: among(one(query.provider), PROVIDERS),
      alertImport: /^\d{1,12}$/.test(one(query.alert)) ? one(query.alert) : "",
    },
  };
}
