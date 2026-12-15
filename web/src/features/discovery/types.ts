// What: short names for the discovery API types (generated from the backend's schema).
// Why: the Jobs page and the source setup screen use the same handful of shapes everywhere.
// Used by: everything under src/features/discovery.

import type { Schemas } from "@/lib/api";

export type SearchCriteria = Schemas["SearchCriteria"];
export type SearchPage = Schemas["SearchPageOut"];
export type SearchResult = Schemas["SearchResultOut"];
export type SearchSummary = Schemas["SearchSummaryOut"];
export type SourceStatus = Schemas["SourceStatusOut"];
export type Listing = Schemas["ListingOut"];
export type ListingDetail = Schemas["ListingDetailOut"];
export type ListingPage = Schemas["ListingPageOut"];
export type GroupMember = Schemas["GroupMemberOut"];
export type Source = Schemas["SourceOut"];
export type Sources = Schemas["SourcesOut"];
export type PortalLink = Schemas["PortalLinkOut"];
export type LinkAnswer = Schemas["LinkOut"];
export type SaveAnswer = Schemas["SaveOut"];
export type AppliedAnswer = Schemas["AppliedOut"];
export type ManualEntryRequest = Schemas["ManualEntryRequest"];
export type ManualEntryAnswer = Schemas["ManualEntryOut"];
export type AlertFixtureImport = Schemas["AlertFixtureImportOut"];
export type AlertFixtureResult = Schemas["AlertFixtureResultOut"];
export type ExampleSearch = Schemas["ExampleSearchOut"];
export type SkillsCheck = Schemas["SkillsCheckOut"];
export type SkillCheckItem = Schemas["SkillCheckItemOut"];
export type SearchRun = Schemas["SearchRunOut"];
export type RunSource = Schemas["RunSourceOut"];
/** The result of a "Run now" background run (app/discovery/schemas.py `RunNowOut`). */
export interface RunNowAnswer {
  search_id: number;
  ran: boolean;
  new_count: number;
  total: number;
  status: "ok" | "partial" | "failed" | "busy";
}
export type Salary = Schemas["SalaryOut"];
export type TimezoneAnswer = Schemas["TimezoneOut"];

export type SourceKind = Listing["source_kind"];
export type LinkStatus = Listing["link_status"];
export type WorkMode = NonNullable<SearchCriteria["work_modes"]>[number];
export type Seniority = NonNullable<SearchCriteria["seniority"]>;
export type PortalName = PortalLink["portal"];
