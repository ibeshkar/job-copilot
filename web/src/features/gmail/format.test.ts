import { describe, expect, it } from "vitest";

import {
  cardHref,
  cardName,
  formatDateTime,
  formatDay,
  plainText,
  stageLabel,
  syncSummary,
  todayIsoDay,
  windowText,
} from "./format";
import { googleSignInUrl } from "./navigation";

describe("dates and periods", () => {
  it("writes an ISO day without shifting it", () => {
    expect(formatDay("2026-09-03")).toMatch(/^3 Sept? 2026$/);
    expect(formatDay("")).toBe("");
    expect(formatDay("soon")).toBe("soon");
  });

  it("returns an empty string for a missing or invalid time", () => {
    expect(formatDateTime(null)).toBe("");
    expect(formatDateTime("not a date")).toBe("");
    expect(formatDateTime("2026-11-20T10:30:00Z")).toContain("2026");
  });

  it("describes an open and a closed period", () => {
    expect(windowText("2026-09-03", null)).toMatch(
      /^Mail from 3 Sept? 2026 until now, and new mail$/,
    );
    expect(windowText("2026-09-03", "2026-10-01")).toMatch(/until 1 Oct 2026 \(not included\)$/);
    expect(windowText(null, null)).toBe("Not chosen yet");
  });

  it("gives today as an ISO day in local time", () => {
    expect(todayIsoDay(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});

describe("names", () => {
  it("uses the board's stage words", () => {
    expect(stageLabel("interview")).toBe("Interview");
    expect(stageLabel("applied")).toBe("Applied");
    expect(stageLabel("on_hold")).toBe("on_hold");
    expect(stageLabel(null)).toBe("");
  });

  it("joins role and employer and drops what is missing", () => {
    expect(cardName("Data Analyst", "Tidewater Labs")).toBe("Data Analyst — Tidewater Labs");
    expect(cardName("", "Tidewater Labs")).toBe("Tidewater Labs");
    expect(cardName(null, null)).toBe("");
  });

  it("removes invisible control characters from email text used as a plain string", () => {
    expect(plainText("Offer‮ gnp.exe\u0007\n  now")).toBe("Offer gnp.exe now");
  });

  it("links a card to the board", () => {
    expect(cardHref(12)).toBe("/board?job=12");
  });
});

describe("googleSignInUrl: the only address the page may leave for", () => {
  it("accepts Google's sign-in page over HTTPS", () => {
    const url = "https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=y";
    expect(googleSignInUrl(url)).toBe(url);
  });

  it("refuses every other address", () => {
    for (const value of [
      "",
      null,
      "http://accounts.google.com/o/oauth2/v2/auth",
      "https://accounts.google.com.evil.example/o/oauth2/v2/auth",
      "https://evil.example/?next=accounts.google.com",
      "https://user:pass@accounts.google.com/o/oauth2/v2/auth",
      "javascript:alert(1)",
      "/gmail",
      "//accounts.google.com/x",
    ]) {
      expect(googleSignInUrl(value), String(value)).toBeNull();
    }
  });
});

describe("syncSummary", () => {
  const base = {
    ok: true,
    message: "server sentence",
    cards_created: 0,
    cards_moved: 0,
    review_added: 0,
    alerts_imported: 0,
  };

  it("words the counts with proper plurals", () => {
    expect(syncSummary({ ...base, cards_moved: 3, review_added: 1 })).toBe(
      "3 cards moved, 1 message needs your review",
    );
    expect(syncSummary({ ...base, cards_created: 1, review_added: 2, alerts_imported: 1 })).toBe(
      "1 card created, 2 messages need your review, 1 job alert sent to discovery",
    );
  });

  it("uses the server's sentence when nothing changed or the run failed", () => {
    expect(syncSummary(base)).toBe("server sentence");
    expect(syncSummary({ ...base, ok: false, cards_moved: 2 })).toBe("server sentence");
  });
});
