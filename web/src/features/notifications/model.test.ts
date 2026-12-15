import { describe, expect, it } from "vitest";

import { at, NOW } from "../overview/test-utils";
import { badgeText, bellLabel, notificationHref, notificationLine } from "./model";
import { makeNotification } from "./test-utils";

describe("notification model", () => {
  it("names the bell with the unread count", () => {
    expect(bellLabel(0)).toBe("Notifications");
    expect(bellLabel(3)).toBe("Notifications, 3 unread");
    // Above nine the badge says "9+": the name contains what is shown (WCAG 2.5.3).
    expect(bellLabel(12)).toBe("Notifications, more than 9 unread");
    expect(badgeText(4)).toBe("4");
    expect(badgeText(12)).toBe("9+");
  });

  it("leads each line with the company", () => {
    expect(notificationLine(makeNotification(), NOW)).toEqual({
      lead: "Nordlicht Robotics",
      text: "moved to Interview",
      detail: "From an email",
    });
    expect(
      notificationLine(makeNotification({ to_status: "rejected", source: "discovery" }), NOW),
    ).toMatchObject({ text: "moved to Closed", detail: "From Find jobs" });
    const review = makeNotification({
      kind: "gmail_review",
      job: null,
      company: "Falkenberg Systems",
      title: "Your application",
      evidence_id: 9,
    });
    expect(notificationLine(review, NOW)).toEqual({
      lead: "Falkenberg Systems",
      text: "an email needs your decision",
      detail: "Your application",
    });
    const interview = makeNotification({
      kind: "interview_soon",
      title: "Interview with the team",
      due_at: at(1, 10),
      timed: true,
    });
    expect(notificationLine(interview, NOW).text).toMatch(/^interview tomorrow, 10:00/i);
    const failed = makeNotification({
      kind: "run_failed",
      job: null,
      title: "Gmail sync",
      run_kind: "gmail_sync",
      error_message: "Google did not answer.",
    });
    expect(notificationLine(failed, NOW)).toEqual({
      lead: null,
      text: "Gmail sync did not finish",
      detail: "Google did not answer.",
    });
    const search = makeNotification({
      kind: "saved_search_new",
      job: null,
      title: "Data in Berlin",
      search_id: 5,
      new_count: 3,
    });
    expect(notificationLine(search, NOW)).toEqual({
      lead: "Data in Berlin",
      text: "3 new results",
      detail: "Saved search",
    });
  });

  it("links each kind to where it is settled", () => {
    expect(notificationHref(makeNotification())).toBe("/board/3");
    expect(notificationHref(makeNotification({ kind: "gmail_review", evidence_id: 9 }))).toBe(
      "/gmail?tab=review&update=message-9",
    );
    expect(
      notificationHref(makeNotification({ kind: "saved_search_new", job: null, search_id: 5 })),
    ).toBe("/jobs?search=5");
    expect(
      notificationHref(makeNotification({ kind: "run_failed", job: null, run_kind: "gmail_sync" })),
    ).toBe("/gmail");
  });
});
