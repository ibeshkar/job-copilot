// What: the search form's values and their mapping to and from the API's `SearchCriteria`.
// Why: the form holds what a person types ("Berlin, Hamburg" in one field, "" for "any");
//      the API wants lists and nulls. Both directions live here so they can be tested and
//      so "Use the example" and "show the last search again" fill the form the same way.
// Used by: SearchForm.tsx, SearchView.tsx, SourcesView.tsx (portal links).

import type { SearchCriteria, Seniority, WorkMode } from "./types";

// The backend's limits (app/discovery/matching.py). Checked here for a message at the field;
// the server checks again.
export const MAX_LIST_ITEMS = 10;
export const MAX_ITEM_CHARS = 60;
export const MAX_ROLE_CHARS = 120;

export interface SearchFormValues {
  role: string;
  /** Comma-separated; at least one must appear. */
  keywordsAny: string;
  /** Comma-separated; every one must appear. */
  keywordsAll: string;
  /** Comma-separated places. */
  locations: string;
  /** Comma-separated countries or regions for "remote in …". */
  remoteIn: string;
  workModes: WorkMode[];
  /** "" = any level. */
  seniority: Seniority | "";
  /** A two-letter language code, "" = any. */
  language: string;
  /** Days as text, "" = any time. */
  postedWithinDays: string;
  includeUnknown: boolean;
  includeSavedListings: boolean;
}

export const EMPTY_FORM: SearchFormValues = {
  role: "",
  keywordsAny: "",
  keywordsAll: "",
  locations: "",
  remoteIn: "",
  workModes: [],
  seniority: "",
  language: "",
  postedWithinDays: "",
  includeUnknown: true,
  includeSavedListings: true,
};

export const WORK_MODES: readonly WorkMode[] = ["remote", "hybrid", "onsite"];
export const SENIORITIES: readonly Seniority[] = ["intern", "junior", "mid", "senior", "lead"];

/** "Kotlin,  Jetpack Compose ,kotlin" -> ["Kotlin", "Jetpack Compose"] (first spelling wins). */
export function splitList(text: string): string[] {
  const seen = new Set<string>();
  const items: string[] = [];
  for (const part of text.split(/[,;\n]/)) {
    const item = part.replace(/\s+/g, " ").trim();
    const key = item.toLowerCase();
    if (!item || seen.has(key)) continue;
    seen.add(key);
    items.push(item);
  }
  return items;
}

export function joinList(items: readonly string[] | null | undefined): string {
  return (items ?? []).join(", ");
}

function isWorkMode(value: string): value is WorkMode {
  return (WORK_MODES as readonly string[]).includes(value);
}

function isSeniority(value: string): value is Seniority {
  return (SENIORITIES as readonly string[]).includes(value);
}

/** What the form sends to the API. Empty fields become empty lists or `null` ("any"). */
export function formToCriteria(values: SearchFormValues): SearchCriteria {
  const days = Number.parseInt(values.postedWithinDays, 10);
  const language = values.language.trim().toLowerCase();
  return {
    role: values.role.replace(/\s+/g, " ").trim(),
    keywords_all: splitList(values.keywordsAll),
    keywords_any: splitList(values.keywordsAny),
    locations: splitList(values.locations),
    remote_in: splitList(values.remoteIn),
    // In the fixed order, whatever order the boxes were ticked in.
    work_modes: WORK_MODES.filter((mode) => values.workModes.includes(mode)),
    seniority: values.seniority === "" ? null : values.seniority,
    language: language === "" ? null : language,
    posted_within_days: Number.isFinite(days) && days > 0 ? days : null,
    include_unknown: values.includeUnknown,
    include_saved_listings: values.includeSavedListings,
  };
}

/** Fills the form from criteria the API returned (the example, or an earlier search). */
export function criteriaToForm(
  criteria: Partial<SearchCriteria> | null | undefined,
): SearchFormValues {
  if (!criteria) return EMPTY_FORM;
  const seniority = criteria.seniority ?? "";
  return {
    role: criteria.role ?? "",
    keywordsAny: joinList(criteria.keywords_any),
    keywordsAll: joinList(criteria.keywords_all),
    locations: joinList(criteria.locations),
    remoteIn: joinList(criteria.remote_in),
    workModes: (criteria.work_modes ?? []).filter(isWorkMode),
    seniority: isSeniority(seniority) ? seniority : "",
    language: criteria.language ?? "",
    postedWithinDays: criteria.posted_within_days ? String(criteria.posted_within_days) : "",
    includeUnknown: criteria.include_unknown ?? true,
    includeSavedListings: criteria.include_saved_listings ?? true,
  };
}

export type SearchFormErrors = Partial<Record<keyof SearchFormValues, string>>;

function listError(text: string, what: string): string | undefined {
  const items = splitList(text);
  if (items.length > MAX_LIST_ITEMS) return `Enter at most ${MAX_LIST_ITEMS} ${what}.`;
  if (items.some((item) => item.length > MAX_ITEM_CHARS)) {
    return `Each entry can have at most ${MAX_ITEM_CHARS} characters.`;
  }
  return undefined;
}

/** Problems the browser can name at the field before anything is sent. */
export function validateForm(values: SearchFormValues): SearchFormErrors {
  const errors: SearchFormErrors = {};
  if (values.role.trim().length > MAX_ROLE_CHARS) {
    errors.role = `The role can have at most ${MAX_ROLE_CHARS} characters.`;
  }
  const lists: [keyof SearchFormValues, string, string][] = [
    ["keywordsAny", values.keywordsAny, "keywords"],
    ["keywordsAll", values.keywordsAll, "keywords"],
    ["locations", values.locations, "places"],
    ["remoteIn", values.remoteIn, "regions"],
  ];
  for (const [field, text, what] of lists) {
    const message = listError(text, what);
    if (message) errors[field] = message;
  }
  if (values.language.trim() && !/^[a-z]{2}$/i.test(values.language.trim())) {
    errors.language = "Use a two-letter language code, such as en or de.";
  }
  if (values.postedWithinDays.trim()) {
    const days = Number(values.postedWithinDays);
    if (!Number.isInteger(days) || days < 1 || days > 365) {
      errors.postedWithinDays = "Enter a number of days between 1 and 365.";
    }
  }
  return errors;
}

const API_FIELD_TO_FORM: Record<string, keyof SearchFormValues> = {
  role: "role",
  keywords_any: "keywordsAny",
  keywords_all: "keywordsAll",
  locations: "locations",
  remote_in: "remoteIn",
  work_modes: "workModes",
  seniority: "seniority",
  language: "language",
  posted_within_days: "postedWithinDays",
};

/**
 * Puts the API's field errors under the form's inputs. The API names them by their place in
 * the request ("criteria.language", "criteria.locations.3"); anything it names that the form
 * does not have is returned in `other` so that it is still shown.
 */
export function apiFieldErrors(fields: Readonly<Record<string, string>>): {
  errors: SearchFormErrors;
  other: Record<string, string>;
} {
  const errors: SearchFormErrors = {};
  const other: Record<string, string> = {};
  for (const [name, message] of Object.entries(fields)) {
    const key = name.replace(/^(body\.)?criteria\./, "").split(".")[0] ?? name;
    const formField = API_FIELD_TO_FORM[key];
    if (formField) errors[formField] = message;
    else other[name] = message;
  }
  return { errors, other };
}

/** True when nothing narrows the search: it would return every newest listing. */
export function isEmptyCriteria(criteria: SearchCriteria): boolean {
  return (
    !criteria.role &&
    !criteria.keywords_all?.length &&
    !criteria.keywords_any?.length &&
    !criteria.locations?.length &&
    !criteria.remote_in?.length &&
    !criteria.work_modes?.length &&
    !criteria.seniority &&
    !criteria.language &&
    !criteria.posted_within_days
  );
}

/** Reads form values saved in the browser (the search that is running). Never throws. */
export function parseStoredForm(raw: string | null): SearchFormValues | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
    const stored = value as Record<string, unknown>;
    const text = (key: keyof SearchFormValues): string =>
      typeof stored[key] === "string" ? (stored[key] as string) : "";
    const seniority = text("seniority");
    return {
      role: text("role"),
      keywordsAny: text("keywordsAny"),
      keywordsAll: text("keywordsAll"),
      locations: text("locations"),
      remoteIn: text("remoteIn"),
      workModes: Array.isArray(stored.workModes)
        ? stored.workModes.filter(
            (mode): mode is WorkMode => typeof mode === "string" && isWorkMode(mode),
          )
        : [],
      seniority: isSeniority(seniority) ? seniority : "",
      language: text("language"),
      postedWithinDays: text("postedWithinDays"),
      includeUnknown: stored.includeUnknown !== false,
      includeSavedListings: stored.includeSavedListings !== false,
    };
  } catch {
    return null;
  }
}
