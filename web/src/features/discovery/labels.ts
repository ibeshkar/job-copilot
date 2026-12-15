// What: the words the Jobs pages use for API values — where a result came from, what a
//       source did not provide, why a link is not shown, how a source's fetch went.
// Why: one vocabulary for the search results, the saved listings and the source setup, and
//      plain functions that can be tested without rendering anything.
// Used by: ListingCard.tsx, SearchSummary.tsx, SavedListingsView.tsx, SourcesView.tsx.

import type { ToneName } from "@/theme/tokens";

import type {
  AlertFixtureResult,
  LinkStatus,
  Listing,
  Source,
  SourceKind,
  SourceStatus,
} from "./types";

export interface LabelWithHelp {
  label: string;
  /** One sentence for the tooltip. */
  description: string;
}

/** Where a result came from. An external search link is never one of these. */
export const SOURCE_KIND_LABELS: Record<SourceKind, LabelWithHelp> = {
  live_search: {
    label: "Live search",
    description: "Found by searching a job source the app is allowed to read.",
  },
  imported_alert: {
    label: "Imported alert",
    description: "Taken from a job-alert email you chose to import.",
  },
  manual_entry: { label: "Manual entry", description: "Added by you by hand." },
};

export function sourceKindLabel(kind: SourceKind): string {
  return SOURCE_KIND_LABELS[kind].label;
}

export const NOT_PROVIDED = "Not provided";

/** The API's names for missing fields (`ListingOut.not_provided`) in words. */
const FIELD_NAMES: Record<string, string> = {
  company: "Employer",
  location: "Location",
  seniority: "Seniority",
  language: "Language",
  posted_at: "Posting date",
  remote: "Work mode",
  description: "Description",
  original_url: "Link to the posting",
  apply_url: "Separate application link",
};

export function fieldName(field: string): string {
  return FIELD_NAMES[field] ?? field.replace(/_/g, " ");
}

/** True when the source did not give this field (the page then says so instead of a blank). */
export function isNotProvided(listing: Pick<Listing, "not_provided">, field: string): boolean {
  return listing.not_provided.includes(field);
}

const WORK_MODE_LABELS: Record<string, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "On-site",
};

/** "Remote", "Hybrid", "On-site"; `null` when the listing does not say. */
export function workModeLabel(remote: string | null | undefined): string | null {
  return (remote && WORK_MODE_LABELS[remote]) || null;
}

const SENIORITY_LABELS: Record<string, string> = {
  intern: "Intern",
  junior: "Junior",
  mid: "Mid-level",
  senior: "Senior",
  lead: "Lead",
};

export function seniorityLabel(seniority: string | null | undefined): string | null {
  if (!seniority) return null;
  return SENIORITY_LABELS[seniority] ?? seniority.charAt(0).toUpperCase() + seniority.slice(1);
}

const LANGUAGE_NAMES: Record<string, string> = {
  en: "English",
  de: "German",
  fr: "French",
  nl: "Dutch",
};

export const LANGUAGE_CODES = Object.keys(LANGUAGE_NAMES);

export function languageLabel(code: string | null | undefined): string | null {
  if (!code) return null;
  return LANGUAGE_NAMES[code.toLowerCase()] ?? code.toUpperCase();
}

/** Why a listing has no clickable link to its posting; `null` when it has one. */
export function linkProblem(status: LinkStatus): string | null {
  switch (status) {
    case "ok":
      return null;
    case "missing":
      return "The source gave no link to the posting.";
    case "rejected":
      return "The source's link was not a secure link on its own website, so it is not shown.";
    case "unresolved":
      return "The email only had a click-tracking link. The app does not follow such links, so there is no link to show.";
  }
}

export interface SourceStatusLabel {
  label: string;
  tone: ToneName;
  /** True when the source did not deliver fresh, complete data. */
  problem: boolean;
}

const SOURCE_STATUS_LABELS: Record<SourceStatus["status"], SourceStatusLabel> = {
  ok: { label: "Fetched", tone: "green", problem: false },
  partial: { label: "Partly fetched", tone: "amber", problem: true },
  rate_limited: { label: "Rate limited", tone: "orange", problem: true },
  stale: { label: "Cached results", tone: "amber", problem: true },
  failed: { label: "Failed", tone: "red", problem: true },
  skipped: { label: "Skipped", tone: "orange", problem: true },
};

export function sourceStatusLabel(status: SourceStatus["status"]): SourceStatusLabel {
  return SOURCE_STATUS_LABELS[status] ?? { label: status, tone: "neutral", problem: true };
}

const ACCESS_LABELS: Record<Source["access"], string> = {
  open_api: "Open API, no key needed",
  free_key_api: "Official API with a free key",
  public_company_feed: "Public company feed",
  partner_credentials_required: "Partner credentials required",
  no_public_api: "No public search API",
};

/** The documented access of a source. Says so plainly when it could not be verified. */
export function accessLabel(source: Pick<Source, "access" | "access_verified">): string {
  if (!source.access_verified) return "Access terms could not be verified";
  return ACCESS_LABELS[source.access] ?? source.access;
}

const ALERT_RESULT_LABELS: Record<AlertFixtureResult["status"], string> = {
  imported: "Imported",
  already_imported: "Already imported",
  opt_in_required: "Not imported: alert import is switched off",
  not_an_alert: "Skipped: not a job alert",
};

export function alertResultLabel(status: AlertFixtureResult["status"]): string {
  return ALERT_RESULT_LABELS[status] ?? status;
}

const PORTAL_NAMES: Record<string, string> = {
  linkedin: "LinkedIn",
  stepstone: "Stepstone",
  xing: "XING",
};

/** A portal as people write it ("linkedin" → "LinkedIn"); an unknown id stays as it is. */
export function portalName(portal: string): string {
  return PORTAL_NAMES[portal] ?? portal;
}

export interface DateOptions {
  /** IANA zone; default: the browser's. Tests pass "UTC". */
  timeZone?: string;
}

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "26 Nov 2026" — `null` for a missing or unreadable date. */
export function formatDate(
  iso: string | null | undefined,
  options: DateOptions = {},
): string | null {
  const date = parse(iso);
  if (!date) return null;
  return new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeZone: options.timeZone,
  }).format(date);
}

/** "1 Dec 2026, 18:55" */
export function formatDateTime(
  iso: string | null | undefined,
  options: DateOptions = {},
): string | null {
  const date = parse(iso);
  if (!date) return null;
  return new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: options.timeZone,
  }).format(date);
}

/**
 * When a rate-limited source may be asked again, relative to `nowMs`:
 * `null` once that time has passed (it can be retried now).
 */
export function retryWait(
  retryAt: string | null | undefined,
  nowMs: number,
  options: DateOptions = {},
): string | null {
  const date = parse(retryAt);
  if (!date || date.getTime() <= nowMs) return null;
  const time = new Intl.DateTimeFormat("en-GB", {
    timeStyle: "short",
    timeZone: options.timeZone,
  }).format(date);
  const sameDay =
    formatDate(date.toISOString(), options) === formatDate(new Date(nowMs).toISOString(), options);
  return sameDay ? `after ${time}` : `after ${formatDateTime(date.toISOString(), options)}`;
}

/** "8 results", "1 result" */
export function countLabel(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

const PROVIDER_NAMES: Record<string, string> = {
  arbeitnow: "Arbeitnow",
  greenhouse: "Greenhouse",
  linkedin: "LinkedIn",
  stepstone: "Stepstone",
  xing: "XING",
  indeed: "Indeed",
  adzuna: "Adzuna",
  // No longer a source (its terms forbid automated access); listings found before stay.
  arbeitsagentur: "Bundesagentur",
  manual: "Manual",
};

/** A provider id as people write it ("stepstone" → "Stepstone"). */
export function providerName(provider: string): string {
  return PROVIDER_NAMES[provider] ?? provider;
}

/**
 * Where a result came from, in two or three words: "LinkedIn alert", "Stepstone alert",
 * "Arbeitnow", "Greenhouse", "Manual".
 */
export function resultSourceLabel(listing: Pick<Listing, "provider" | "source_kind">): string {
  if (listing.source_kind === "manual_entry") return "Manual";
  const name = providerName(listing.provider);
  return listing.source_kind === "imported_alert" ? `${name} alert` : name;
}

/**
 * How old a role is, short: "just now", "35m ago", "2h ago", "1d ago", "3w ago"; for anything
 * older than 8 weeks the date. `null` for a missing date.
 */
export function ageLabel(
  iso: string | null | undefined,
  nowMs: number,
  options: DateOptions = {},
): string | null {
  const date = parse(iso);
  if (!date) return null;
  const minutes = Math.max(0, Math.floor((nowMs - date.getTime()) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 14) return `${days}d ago`;
  const weeks = Math.floor(days / 7);
  if (weeks <= 8) return `${weeks}w ago`;
  return formatDate(date.toISOString(), options);
}

/** "07:00" in a zone as the user reads it, with the day when it isn't today: "Tue 07:00". */
export function formatRunTime(
  iso: string | null | undefined,
  timeZone: string,
  nowMs: number = Date.now(),
): string | null {
  const date = parse(iso);
  if (!date) return null;
  const day = (value: Date): string =>
    new Intl.DateTimeFormat("en-GB", { timeZone, dateStyle: "short" }).format(value);
  const time = new Intl.DateTimeFormat("en-GB", { timeZone, timeStyle: "short" }).format(date);
  if (day(date) === day(new Date(nowMs))) return `today ${time}`;
  if (day(date) === day(new Date(nowMs + 24 * 3600 * 1000))) return `tomorrow ${time}`;
  const weekday = new Intl.DateTimeFormat("en-GB", { timeZone, weekday: "short" }).format(date);
  return `${weekday} ${time}`;
}

/** "12 new jobs" / "1 new job". */
export function newJobsLabel(count: number): string {
  return `${count} new ${count === 1 ? "job" : "jobs"}`;
}
