import { describe, expect, it } from "vitest";

import {
  agoText,
  attentionLine,
  dueText,
  isOverdue,
  itemHref,
  needsAttention,
  nextActions,
  recentChanges,
  setupSteps,
  upcomingInterviews,
} from "./model";
import { at, makeAction, makeItem, NOW } from "./test-utils";

describe("upcomingInterviews", () => {
  it("keeps interview actions from today to seven days ahead, soonest first", () => {
    const items = [
      makeAction(1, "Interview", at(3), "interview"),
      makeAction(2, "Interview", at(0, 8), "interview"), // earlier today: still today
      makeAction(3, "Technical interview", at(1), "applied"), // the action says interview
      makeAction(4, "Interview", at(9), "interview"), // too far
      makeAction(5, "Interview", at(-1), "interview"), // yesterday
      makeAction(6, "Send the portfolio", at(2), "applied"), // not an interview
      makeAction(7, "Interview", at(2), "rejected"), // closed
    ];
    expect(upcomingInterviews(items, NOW).map((item) => item.id)).toEqual([
      "action-2",
      "action-3",
      "action-1",
    ]);
  });
});

describe("nextActions", () => {
  it("lists the other actions, overdue first, without the upcoming interviews", () => {
    const items = [
      makeAction(1, "Interview", at(1), "interview"),
      makeAction(2, "Follow up", at(4)),
      makeAction(3, "Send references", at(-2)),
      makeItem(),
    ];
    expect(nextActions(items, NOW).map((item) => item.id)).toEqual(["action-3", "action-2"]);
    expect(isOverdue(items[2]!, NOW)).toBe(true);
    expect(isOverdue(items[1]!, NOW)).toBe(false);
  });
});

describe("needsAttention and recentChanges", () => {
  it("splits the feed by kind", () => {
    const items = [
      makeItem({ id: "move-2" }),
      makeItem({ id: "review-1", kind: "gmail_review", evidence_id: 9 }),
      makeItem({ id: "approval-3", kind: "approval", detail: "draft_review" }),
      makeItem({ id: "run-x", kind: "run_failed", run_kind: "analyse_fit" }),
      makeAction(4, "Follow up", at(1)),
      makeItem({ id: "move-1" }),
    ];
    expect(needsAttention(items).map((item) => item.id)).toEqual([
      "review-1",
      "approval-3",
      "run-x",
    ]);
    expect(recentChanges(items).map((item) => item.id)).toEqual(["move-2", "move-1"]);
    expect(recentChanges(items, 1)).toHaveLength(1);
  });
});

describe("attentionLine", () => {
  it("leads with the company when one is known", () => {
    const email = makeItem({ kind: "gmail_review", job: null, company: "Falkenberg Systems" });
    expect(attentionLine(email)).toEqual({
      company: "Falkenberg Systems",
      text: "an email needs your decision",
    });
    expect(attentionLine(makeItem({ kind: "approval", detail: "draft_review" }))).toEqual({
      company: "Nordlicht Robotics",
      text: "review the draft",
    });
    expect(attentionLine(makeItem({ kind: "run_failed", title: "Fit check" }))).toEqual({
      company: "Nordlicht Robotics",
      text: "fit check did not finish",
    });
  });

  it("stands alone without a company", () => {
    expect(attentionLine(makeItem({ kind: "gmail_review", job: null }))).toEqual({
      company: null,
      text: "An email needs your decision",
    });
    expect(attentionLine(makeItem({ kind: "run_failed", job: null, title: "Gmail sync" }))).toEqual(
      { company: null, text: "Gmail sync did not finish" },
    );
  });
});

describe("itemHref", () => {
  it("leads each kind to the place where it is settled", () => {
    expect(itemHref(makeItem())).toBe("/board/3");
    expect(itemHref(makeItem({ kind: "gmail_review", evidence_id: 9 }))).toBe(
      "/gmail?tab=review&update=message-9",
    );
    expect(itemHref(makeItem({ kind: "gmail_review", evidence_id: null }))).toBe(
      "/gmail?tab=review",
    );
    expect(itemHref(makeItem({ kind: "run_failed", job: null, run_kind: "gmail_sync" }))).toBe(
      "/gmail",
    );
    expect(
      itemHref(makeItem({ kind: "run_failed", job: null, run_kind: "ingest_documents" })),
    ).toBe("/memory#documents");
  });
});

describe("setupSteps", () => {
  it("marks each first step done from stored state", () => {
    const steps = setupSteps({ hasDocuments: true, jobCount: 0, gmailConnected: false });
    expect(steps.map((step) => [step.id, step.done])).toEqual([
      ["cv", true],
      ["job", false],
      ["gmail", false],
    ]);
  });
});

describe("time text", () => {
  it("names nearby days and adds the time when one was set", () => {
    expect(dueText(at(0, 14), true, NOW)).toBe("Today, 14:00");
    expect(dueText(at(1), false, NOW)).toBe("Tomorrow");
    expect(dueText(at(-1), false, NOW)).toBe("Yesterday");
    expect(dueText(at(3, 9), true, NOW)).toMatch(/^Thu, Dec 17, 09:00$/);
    expect(agoText(new Date(NOW.getTime() - 20_000).toISOString(), NOW)).toBe("just now");
    expect(agoText(new Date(NOW.getTime() - 5 * 60_000).toISOString(), NOW)).toBe("5 min ago");
    expect(agoText(at(0, 6), NOW)).toBe("3 h ago");
    expect(agoText(at(-1, 6), NOW)).toBe("Yesterday");
  });
});
