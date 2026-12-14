import { describe, expect, it } from "vitest";

import { parseJobsQuery, NO_FILTERS } from "./filters";
import {
  accessLabel,
  alertResultLabel,
  countLabel,
  fieldName,
  formatDate,
  formatDateTime,
  isNotProvided,
  languageLabel,
  linkProblem,
  portalName,
  retryWait,
  seniorityLabel,
  sourceKindLabel,
  sourceStatusLabel,
  workModeLabel,
} from "./labels";

describe("origin labels", () => {
  it("names the three origins of a result", () => {
    expect(sourceKindLabel("live_search")).toBe("Live search");
    expect(sourceKindLabel("imported_alert")).toBe("Imported alert");
    expect(sourceKindLabel("manual_entry")).toBe("Manual entry");
  });
});

describe("missing information", () => {
  it("knows which fields a source did not provide and names them in words", () => {
    const listing = { not_provided: ["posted_at", "remote", "apply_url"] };
    expect(isNotProvided(listing, "posted_at")).toBe(true);
    expect(isNotProvided(listing, "company")).toBe(false);
    expect(fieldName("posted_at")).toBe("Posting date");
    expect(fieldName("remote")).toBe("Work mode");
    expect(fieldName("some_new_field")).toBe("some new field");
  });

  it("returns null, never a guess, for unknown work mode, level and language", () => {
    expect(workModeLabel("unknown")).toBeNull();
    expect(workModeLabel("onsite")).toBe("On-site");
    expect(seniorityLabel(null)).toBeNull();
    expect(seniorityLabel("mid")).toBe("Mid-level");
    expect(seniorityLabel("principal")).toBe("Principal");
    expect(languageLabel(null)).toBeNull();
    expect(languageLabel("de")).toBe("German");
    expect(languageLabel("pl")).toBe("PL");
  });
});

describe("linkProblem", () => {
  it("is silent for a validated link and explains every other status", () => {
    expect(linkProblem("ok")).toBeNull();
    expect(linkProblem("missing")).toMatch(/gave no link/);
    expect(linkProblem("rejected")).toMatch(/not a secure link on its own website/);
    expect(linkProblem("unresolved")).toMatch(/click-tracking link/);
  });
});

describe("source labels", () => {
  it("writes the portals as people do and leaves an unknown id alone", () => {
    expect(["linkedin", "stepstone", "xing"].map(portalName)).toEqual([
      "LinkedIn",
      "Stepstone",
      "XING",
    ]);
    expect(portalName("monster")).toBe("monster");
  });

  it("marks every status but ok as a problem", () => {
    expect(sourceStatusLabel("ok")).toMatchObject({ label: "Fetched", problem: false });
    for (const status of ["partial", "rate_limited", "stale", "failed", "skipped"] as const) {
      expect(sourceStatusLabel(status).problem).toBe(true);
    }
    expect(sourceStatusLabel("rate_limited").label).toBe("Rate limited");
  });

  it("says plainly when the access terms could not be verified", () => {
    expect(accessLabel({ access: "open_api", access_verified: true })).toBe(
      "Open API, no key needed",
    );
    expect(accessLabel({ access: "partner_credentials_required", access_verified: true })).toBe(
      "Partner credentials required",
    );
    expect(accessLabel({ access: "no_public_api", access_verified: false })).toBe(
      "Access terms could not be verified",
    );
  });

  it("words the result of an alert import", () => {
    expect(alertResultLabel("imported")).toBe("Imported");
    expect(alertResultLabel("already_imported")).toBe("Already imported");
    expect(alertResultLabel("opt_in_required")).toMatch(/switched off/);
    expect(alertResultLabel("not_an_alert")).toMatch(/not a job alert/);
  });
});

describe("dates", () => {
  const utc = { timeZone: "UTC" };

  it("formats dates and times, and gives null for a missing one", () => {
    expect(formatDate("2026-11-26T10:00:00Z", utc)).toBe("26 Nov 2026");
    expect(formatDateTime("2026-12-01T18:55:16Z", utc)).toBe("1 Dec 2026, 18:55");
    expect(formatDate(null)).toBeNull();
    expect(formatDateTime("not a date")).toBeNull();
  });

  it("says when a rate-limited source can be retried, and null once the time has passed", () => {
    const now = Date.parse("2026-12-01T18:00:00Z");
    expect(retryWait("2026-12-01T18:05:00Z", now, utc)).toBe("after 18:05");
    expect(retryWait("2026-12-02T09:30:00Z", now, utc)).toBe("after 2 Dec 2026, 09:30");
    expect(retryWait("2026-12-01T17:59:00Z", now, utc)).toBeNull();
    expect(retryWait(null, now, utc)).toBeNull();
  });

  it("counts with the right noun", () => {
    expect(countLabel(1, "result")).toBe("1 result");
    expect(countLabel(8, "result")).toBe("8 results");
  });
});

describe("parseJobsQuery", () => {
  it("opens the search view by default and ignores unknown values", () => {
    expect(parseJobsQuery({})).toEqual({ view: "search", filters: NO_FILTERS });
    expect(parseJobsQuery({ view: "other", provider: "evil", source_kind: "x" })).toEqual({
      view: "search",
      filters: NO_FILTERS,
    });
  });

  it("opens the saved view with the filters of a link from the source setup", () => {
    expect(
      parseJobsQuery({
        view: "saved",
        provider: ["linkedin", "xing"],
        source_kind: "imported_alert",
      }),
    ).toEqual({
      view: "saved",
      filters: { ...NO_FILTERS, provider: "linkedin", sourceKind: "imported_alert" },
    });
  });

  it("opens one imported alert email's listings from the Inbox; a malformed id is ignored", () => {
    expect(parseJobsQuery({ view: "saved", alert: "12" })).toEqual({
      view: "saved",
      filters: { ...NO_FILTERS, alertImport: "12" },
    });
    expect(parseJobsQuery({ view: "saved", alert: "12; drop" }).filters.alertImport).toBe("");
  });
});
