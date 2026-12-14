import { describe, expect, it } from "vitest";

import {
  alertListingsHref,
  formatInterviewTime,
  gmailSearchUrl,
  gmailThreadUrl,
  groupSignals,
  matchesSearch,
  parseInboxTab,
  parseUpdateParam,
  rowTime,
  senderLines,
  signalParts,
  updateLogoDomain,
  updateName,
  updateTypeLine,
  withParam,
} from "./inbox";
import { makeAlertUpdate, makeReviewUpdate, makeUpdate } from "./test-utils";

describe("the Inbox address", () => {
  it("reads only known tabs and well-formed update ids", () => {
    expect(parseInboxTab("review")).toBe("review");
    expect(parseInboxTab("alerts")).toBe("alerts");
    expect(parseInboxTab("spam")).toBe("all");
    expect(parseInboxTab(null)).toBe("all");
    expect(parseUpdateParam("message-12")).toBe("message-12");
    expect(parseUpdateParam("alert-3")).toBe("alert-3");
    expect(parseUpdateParam("message-<script>")).toBeNull();
    expect(parseUpdateParam("12")).toBeNull();
  });

  it("sets or removes one parameter and keeps the others", () => {
    const params = new URLSearchParams("tab=review&update=message-1");
    expect(withParam("/gmail", params, "update", "message-2")).toBe(
      "/gmail?tab=review&update=message-2",
    );
    expect(withParam("/gmail", params, "update", null)).toBe("/gmail?tab=review");
    expect(withParam("/gmail", new URLSearchParams(), "update", null)).toBe("/gmail");
  });
});

describe("a row", () => {
  it("is named after the employer, else the card's company, else the sender; alerts by portal", () => {
    expect(updateName(makeUpdate())).toBe("Nordlicht Robotics");
    const noEmployer = makeUpdate();
    noEmployer.message = { ...noEmployer.message!, employer: null };
    expect(updateName(noEmployer)).toBe("Nordlicht Robotics"); // the card's company
    const onlySender = makeReviewUpdate();
    onlySender.message = { ...onlySender.message!, employer: null, sender_name: "" };
    expect(updateName(onlySender)).toBe("falkenberg-systems.example");
    expect(updateName(makeAlertUpdate())).toBe("LinkedIn");
  });

  it("uses the card's logo domain first, then the sender's, and the portal's for alerts", () => {
    const update = makeUpdate();
    update.job = { ...update.job!, company_domain: "nordlicht.example" };
    expect(updateLogoDomain(update)).toBe("nordlicht.example");
    expect(updateLogoDomain(makeAlertUpdate())).toBe("linkedin.com");
  });

  it("says the type, or how many listings an alert brought", () => {
    expect(updateTypeLine(makeUpdate())).toBe("Interview invitation");
    expect(updateTypeLine(makeAlertUpdate())).toBe("3 listings imported");
  });

  it("shows the time today, Yesterday, a day this year or a day with its year", () => {
    const now = new Date(2026, 11, 14, 12, 0);
    expect(rowTime(new Date(2026, 11, 14, 9, 5).toISOString(), now)).toBe("09:05");
    expect(rowTime(new Date(2026, 11, 13, 23, 0).toISOString(), now)).toBe("Yesterday");
    expect(rowTime(new Date(2026, 10, 2, 9, 0).toISOString(), now)).toBe("Nov 2");
    expect(rowTime(new Date(2025, 10, 2, 9, 0).toISOString(), now)).toBe("Nov 2, 2025");
    expect(rowTime("not a date", now)).toBe("");
  });

  it("is found by any loaded field, every word must match", () => {
    const update = makeUpdate();
    expect(matchesSearch(update, "")).toBe(true);
    expect(matchesSearch(update, "nordlicht")).toBe(true);
    expect(matchesSearch(update, "Einladung NR-2041")).toBe(true);
    expect(matchesSearch(update, "machine interview")).toBe(true);
    expect(matchesSearch(update, "nordlicht offer")).toBe(false);
    expect(matchesSearch(makeAlertUpdate(), "linkedin")).toBe(true);
  });
});

describe("the detail", () => {
  it("splits a matched phrase into where it matched and the words", () => {
    expect(signalParts("subject: einladung zum vorstellungsgespräch")).toEqual({
      where: "subject",
      phrase: "einladung zum vorstellungsgespräch",
    });
    expect(signalParts("an unlabelled phrase")).toEqual({
      where: null,
      phrase: "an unlabelled phrase",
    });
  });

  it("groups the rule phrases by where they were found, each once", () => {
    expect(
      groupSignals([
        "body: invite you to a … interview",
        "subject: interview",
        "body: interview",
        "subject: interview",
        "an unlabelled phrase",
        "header: x",
      ]),
    ).toEqual([
      { label: "In the subject", phrases: ["interview"] },
      { label: "In the email", phrases: ["invite you to a … interview", "interview"] },
    ]);
    expect(groupSignals([])).toEqual([]);
    expect(groupSignals(null)).toEqual([]);
  });

  it("names the company or sender first and the domain second", () => {
    expect(senderLines(makeUpdate())).toEqual({
      name: "Nordlicht Robotics",
      domain: "nordlicht-robotics.example",
    });
    const fromSender = makeUpdate();
    if (fromSender.message) {
      fromSender.message.employer = null;
      fromSender.message.sender_name = "Talent Team";
    }
    fromSender.job = null;
    expect(senderLines(fromSender)).toEqual({
      name: "Talent Team",
      domain: "nordlicht-robotics.example",
    });
    // Only a domain: it is the name, and not repeated.
    if (fromSender.message) fromSender.message.sender_name = "";
    expect(senderLines(fromSender)).toEqual({ name: "nordlicht-robotics.example", domain: null });
    expect(senderLines(makeAlertUpdate()).name).toBe("LinkedIn job alerts");
  });

  it("states the interview time in the zone the email named", () => {
    expect(formatInterviewTime("2026-12-16T09:00:00Z", "Europe/Berlin")).toBe("Dec 16 · 10:00 CET");
    expect(formatInterviewTime("2026-06-16T08:00:00Z", "Europe/Berlin")).toBe(
      "Jun 16 · 10:00 CEST",
    );
    expect(formatInterviewTime("2026-12-16T14:30:00Z", "UTC")).toBe("Dec 16 · 14:30 UTC");
    expect(formatInterviewTime("not a date", "UTC")).toBe("");
    // An unknown zone falls back to the viewer's own instead of failing.
    expect(formatInterviewTime("2026-12-16T09:00:00Z", "Mars/Olympus")).toMatch(/^Dec 1[67] · /);
  });

  it("opens the thread in the connected Gmail account, or searches for the subject", () => {
    expect(gmailThreadUrl("mira@example.com", "18c2a")).toBe(
      "https://mail.google.com/mail/?authuser=mira%40example.com#all/18c2a",
    );
    expect(gmailThreadUrl(null, "18c2a")).toBeNull();
    expect(gmailThreadUrl("mira@example.com", "../evil")).toBeNull();
    expect(gmailSearchUrl("mira@example.com", 'Your "application"')).toBe(
      "https://mail.google.com/mail/?authuser=mira%40example.com#search/subject%3A%22Your%20application%22",
    );
    expect(gmailSearchUrl(null, "")).toBeNull();
  });

  it("links an alert to exactly its listings in Find jobs, or to its portal's for old imports", () => {
    expect(alertListingsHref(makeAlertUpdate())).toBe("/jobs?view=saved&alert=3");
    const old = makeAlertUpdate();
    old.alert = { ...old.alert!, has_listing_ids: false };
    expect(alertListingsHref(old)).toBe(
      "/jobs?view=saved&source_kind=imported_alert&provider=linkedin",
    );
  });
});
