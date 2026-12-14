// What: builders for discovery API objects, for the tests of this feature.
// Why: a test should spell out only what it is about; everything else is a plausible default
//      (the shapes of the offline fixtures).

import type { Listing, SearchPage, SearchResult, Source, SourceStatus } from "./types";

export function makeListing(overrides: Partial<Listing> = {}): Listing {
  return {
    id: 1,
    provider: "arbeitnow",
    provider_name: "Arbeitnow",
    source_kind: "live_search",
    data_origin: "fixture",
    coverage_note: null,
    attribution: {
      name: "Arbeitnow",
      url: "https://www.arbeitnow.com",
      text: "Job data from Arbeitnow (arbeitnow.com), free public job board API.",
    },
    title: "Senior Android Engineer (m/w/d)",
    company: "Nordlicht Mobility GmbH",
    location: "Berlin",
    remote: "onsite",
    seniority: "senior",
    language: "en",
    language_source: "detected",
    posted_at: "2026-11-26T10:00:00Z",
    first_seen_at: "2026-12-01T18:55:16Z",
    last_seen_at: "2026-12-01T18:55:16Z",
    fetched_at: "2026-12-01T18:55:16Z",
    description_excerpt: "You will build and shape our Android app for shared e-bikes.",
    has_description: true,
    tags: ["Android", "Kotlin"],
    original_url: "https://www.arbeitnow.com/jobs/companies/nordlicht/senior-android-900001",
    original_host: "www.arbeitnow.com",
    apply_url: null,
    link_status: "ok",
    not_provided: ["apply_url"],
    group_id: 1,
    group_size: 1,
    other_sources: [],
    actions: {
      opened_at: null,
      apply_link_opened_at: null,
      saved_job_id: null,
      saved_at: null,
      applied_confirmed_at: null,
      board_status: null,
    },
    ...overrides,
  };
}

export function makeSourceStatus(overrides: Partial<SourceStatus> = {}): SourceStatus {
  return {
    source_id: "arbeitnow",
    source: "arbeitnow",
    name: "Arbeitnow",
    status: "ok",
    message: "",
    error: null,
    fetched_at: "2026-12-01T18:55:16Z",
    last_success_at: "2026-12-01T18:55:16Z",
    from_cache: false,
    backoff_until: null,
    fetched_count: 16,
    matched_count: 8,
    data_origin: "live",
    coverage: "The newest ads on Arbeitnow's boards. Not a full market search.",
    attribution: {
      name: "Arbeitnow",
      url: "https://www.arbeitnow.com",
      text: "Job data from Arbeitnow (arbeitnow.com), free public job board API.",
    },
    filter_gaps: [],
    ...overrides,
  };
}

export function makeResult(listing: Partial<Listing> = {}): SearchResult {
  return {
    listing: makeListing(listing),
    score: 13,
    matched: ["role", "keyword: Kotlin"],
    unknown: [],
    is_new: false,
  };
}

export function makeSearchPage(overrides: Partial<SearchPage> = {}): SearchPage {
  return {
    search_id: 1,
    criteria: {
      role: "Senior Android Engineer",
      keywords_all: [],
      keywords_any: ["Kotlin", "Jetpack Compose"],
      locations: ["Berlin"],
      remote_in: ["Germany"],
      work_modes: [],
      seniority: null,
      language: null,
      posted_within_days: null,
      include_unknown: true,
      include_saved_listings: true,
    },
    query: "Senior Android Engineer · Berlin or remote in Germany · Kotlin or Jetpack Compose",
    interpreted: { role_terms: ["android", "engineer"], seniority: "senior" },
    ran_at: "2026-12-01T18:55:16Z",
    data_origin: "live",
    partial: false,
    enabled_sources: ["arbeitnow"],
    sources: [makeSourceStatus()],
    results: [makeResult()],
    total: 1,
    page: 1,
    page_size: 20,
    pages: 1,
    portal_links: [
      {
        portal: "linkedin",
        name: "LinkedIn",
        url: "https://www.linkedin.com/jobs/search/?keywords=Senior+Android+Engineer&location=Berlin",
        note: "Opens the portal's own search in your browser. Results there are not imported.",
      },
      {
        portal: "stepstone",
        name: "Stepstone",
        url: "https://www.stepstone.de/jobs/senior-android-engineer/in-berlin",
        note: "Opens the portal's own search in your browser. Results there are not imported.",
      },
      {
        portal: "xing",
        name: "XING",
        url: "https://www.xing.com/jobs/search?keywords=Senior+Android+Engineer&location=Berlin",
        note: "Opens the portal's own search in your browser. Results there are not imported.",
      },
    ],
    notes: ["LinkedIn, Stepstone and XING are not searched live (no API available to this app)."],
    new_count: 0,
    new_only: false,
    last_viewed_at: null,
    ...overrides,
  };
}

export function makeSource(overrides: Partial<Source> = {}): Source {
  return {
    id: "arbeitnow",
    source: "arbeitnow",
    name: "Arbeitnow",
    integration: "live_search",
    access: "open_api",
    coverage: "The newest ads on Arbeitnow's boards. Not a full market search.",
    attribution: {
      name: "Arbeitnow",
      url: "https://www.arbeitnow.com",
      text: "Job data from Arbeitnow (arbeitnow.com), free public job board API.",
    },
    permitted_use: "Free public API without a key.",
    docs_url: "https://www.arbeitnow.com/blog/job-board-api",
    verified_on: "2026-12-01",
    access_verified: true,
    missing_credentials: null,
    data_origin: "live",
    enabled: true,
    board_token: null,
    company: null,
    last_success_at: null,
    last_result_count: null,
    last_error: null,
    last_error_at: null,
    backoff_until: null,
    alerts_opt_in: null,
    alerts_opt_in_at: null,
    alert_listing_count: null,
    alert_help_url: null,
    alert_settings_url: null,
    alert_settings_path: null,
    alert_senders: [],
    last_alert_at: null,
    terms_url: null,
    configured: null,
    calls_used: null,
    calls_budget: null,
    budget_resets_on: null,
    off_by_default: false,
    ...overrides,
  };
}

export function makePortal(
  id: "linkedin" | "stepstone" | "xing" | "indeed",
  overrides: Partial<Source> = {},
): Source {
  const names = {
    linkedin: "LinkedIn",
    stepstone: "Stepstone",
    xing: "XING",
    indeed: "Indeed",
  } as const;
  return makeSource({
    id,
    source: id,
    name: names[id],
    integration: "alert_import",
    access: id === "linkedin" ? "partner_credentials_required" : "no_public_api",
    access_verified: id !== "xing",
    coverage: `Only the jobs ${names[id]} sends you in job-alert emails. No live search.`,
    permitted_use:
      id === "xing" ? "Not verified: XING's pages refused automated access." : "Not used.",
    missing_credentials: "A partner agreement.",
    attribution: {
      name: names[id],
      url: `https://www.${id}.example/`,
      text: `Imported from your ${names[id]} job-alert emails.`,
    },
    enabled: null,
    alerts_opt_in: false,
    alert_listing_count: 0,
    alert_help_url: `https://help.${id}.example/alerts`,
    ...overrides,
  });
}
