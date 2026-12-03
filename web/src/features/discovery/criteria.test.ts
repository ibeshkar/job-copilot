import { describe, expect, it } from "vitest";

import {
  apiFieldErrors,
  criteriaToForm,
  EMPTY_FORM,
  formToCriteria,
  isEmptyCriteria,
  parseStoredForm,
  splitList,
  validateForm,
  type SearchFormValues,
} from "./criteria";
import type { SearchCriteria } from "./types";

// GET /discovery/example-search: "Senior Android Engineer, Berlin or remote in Germany,
// Kotlin or Jetpack Compose".
const EXAMPLE: SearchCriteria = {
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
};

describe("splitList", () => {
  it("splits on commas, trims, drops empties and repeated entries", () => {
    expect(splitList(" Kotlin,  Jetpack   Compose ,, kotlin ;Rx\nFlow")).toEqual([
      "Kotlin",
      "Jetpack Compose",
      "Rx",
      "Flow",
    ]);
    expect(splitList("   ")).toEqual([]);
  });
});

describe("criteria <-> form", () => {
  it("fills the form from the example and every field stays plain, editable text", () => {
    expect(criteriaToForm(EXAMPLE)).toEqual({
      ...EMPTY_FORM,
      role: "Senior Android Engineer",
      keywordsAny: "Kotlin, Jetpack Compose",
      locations: "Berlin",
      remoteIn: "Germany",
    });
  });

  it("sends back exactly the example when nothing was edited", () => {
    expect(formToCriteria(criteriaToForm(EXAMPLE))).toEqual(EXAMPLE);
  });

  it("maps every edited field: lists, work modes in a fixed order, level, language, days", () => {
    const values: SearchFormValues = {
      role: "  Android   Developer ",
      keywordsAny: "Kotlin",
      keywordsAll: "Compose, Coroutines",
      locations: "Berlin, Hamburg",
      remoteIn: "Germany, Austria",
      workModes: ["onsite", "remote"],
      seniority: "senior",
      language: "DE",
      postedWithinDays: "14",
      includeUnknown: false,
      includeSavedListings: false,
    };
    const criteria = formToCriteria(values);
    expect(criteria).toEqual({
      role: "Android Developer",
      keywords_any: ["Kotlin"],
      keywords_all: ["Compose", "Coroutines"],
      locations: ["Berlin", "Hamburg"],
      remote_in: ["Germany", "Austria"],
      work_modes: ["remote", "onsite"],
      seniority: "senior",
      language: "de",
      posted_within_days: 14,
      include_unknown: false,
      include_saved_listings: false,
    });
    // And back: the form shows what the server stored.
    expect(formToCriteria(criteriaToForm(criteria))).toEqual(criteria);
  });

  it("treats empty fields as 'any' and survives missing or unknown values from the API", () => {
    expect(formToCriteria(EMPTY_FORM)).toMatchObject({
      role: "",
      seniority: null,
      language: null,
      posted_within_days: null,
      work_modes: [],
    });
    expect(criteriaToForm(null)).toEqual(EMPTY_FORM);
    expect(criteriaToForm({ role: "QA" })).toEqual({ ...EMPTY_FORM, role: "QA" });
    expect(isEmptyCriteria(formToCriteria(EMPTY_FORM))).toBe(true);
    expect(isEmptyCriteria(EXAMPLE)).toBe(false);
  });
});

describe("validateForm", () => {
  it("accepts the example and an empty form", () => {
    expect(validateForm(criteriaToForm(EXAMPLE))).toEqual({});
    expect(validateForm(EMPTY_FORM)).toEqual({});
  });

  it("names the field for too many entries, long entries, bad language and bad days", () => {
    const errors = validateForm({
      ...EMPTY_FORM,
      role: "x".repeat(121),
      keywordsAny: Array.from({ length: 11 }, (_, index) => `k${index}`).join(","),
      locations: "y".repeat(61),
      language: "english",
      postedWithinDays: "0",
    });
    expect(errors.role).toMatch(/at most 120/);
    expect(errors.keywordsAny).toMatch(/at most 10 keywords/);
    expect(errors.locations).toMatch(/at most 60 characters/);
    expect(errors.language).toMatch(/two-letter/);
    expect(errors.postedWithinDays).toMatch(/between 1 and 365/);
  });
});

describe("apiFieldErrors", () => {
  it("puts the API's messages under the matching inputs and keeps the rest", () => {
    const { errors, other } = apiFieldErrors({
      "criteria.language": "String should match pattern '^[a-z]{2}$'",
      "criteria.locations.3": "Each entry can have at most 60 characters.",
      page_size: "Input should be less than or equal to 50",
    });
    expect(errors).toEqual({
      language: "String should match pattern '^[a-z]{2}$'",
      locations: "Each entry can have at most 60 characters.",
    });
    expect(other).toEqual({ page_size: "Input should be less than or equal to 50" });
  });
});

describe("parseStoredForm", () => {
  it("restores what was saved and ignores anything broken", () => {
    const values = { ...criteriaToForm(EXAMPLE), workModes: ["remote"], seniority: "lead" };
    expect(parseStoredForm(JSON.stringify(values))).toEqual(values);
    expect(parseStoredForm(null)).toBeNull();
    expect(parseStoredForm("{not json")).toBeNull();
    expect(parseStoredForm("[1,2]")).toBeNull();
    expect(
      parseStoredForm(
        JSON.stringify({ role: 7, workModes: ["remote", "moon"], seniority: "boss" }),
      ),
    ).toEqual({ ...EMPTY_FORM, workModes: ["remote"] });
  });
});
