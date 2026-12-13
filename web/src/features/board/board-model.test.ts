import { describe, expect, it } from "vitest";

import {
  applyTransition,
  closedColumnKey,
  countShown,
  dateLine,
  DEFAULT_SORT,
  dueLine,
  firstDirection,
  formatShortDate,
  formatTime,
  sortCards,
  stageDate,
  viewFromParam,
  whereLabel,
  describeMove,
  employerLabel,
  fitLabel,
  fitTone,
  groupBoard,
  hasFilters,
  matchesFilters,
  moveTargets,
  nextAction,
  NO_FILTERS,
  noticeFor,
  noticeText,
  originHints,
  parseDay,
  sourceLabel,
  stageOf,
} from "./board-model";
import { makeBoard, makeCard, makeTransition } from "./testing";

const cards = [
  makeCard({ id: 1, title: "Data Analyst", company: "Lumen Health", status: "saved" }),
  makeCard({
    id: 2,
    title: "BI Developer",
    company: "Nordwind",
    status: "applied",
    notes: "Referred by Sam",
    waiting_for_you: true,
  }),
  makeCard({ id: 3, title: "ML Engineer", company: "Lumen Labs", status: "interview" }),
];

describe("groupBoard", () => {
  it("always returns the five stages in board order", () => {
    const columns = groupBoard(makeBoard(cards));
    expect(columns.map((column) => column.stage)).toEqual([
      "saved",
      "applied",
      "interview",
      "offer",
      "rejected",
    ]);
    expect(columns.map((column) => column.cards.length)).toEqual([1, 1, 1, 0, 0]);
    expect(groupBoard(undefined).map((column) => column.cards.length)).toEqual([0, 0, 0, 0, 0]);
  });

  it("keeps a card with an unknown status visible under Saved", () => {
    const board = makeBoard([]);
    board.columns.push({
      status: "archived",
      label: "Archived",
      cards: [makeCard({ id: 9, status: "archived" })],
    });
    expect(groupBoard(board)[0]?.cards.map((card) => card.id)).toEqual([9]);
    expect(stageOf({ status: "archived" })).toBe("saved");
  });

  it("filters by search words and keeps the unfiltered count per stage", () => {
    const columns = groupBoard(makeBoard(cards), { query: "lumen", waitingOnly: false });
    expect(columns.map((column) => column.cards.map((card) => card.id))).toEqual([
      [1],
      [],
      [3],
      [],
      [],
    ]);
    expect(columns[1]?.total).toBe(1);
    expect(countShown(columns)).toBe(2);
  });
});

describe("filters", () => {
  it("matches role, employer, notes and next action, every word, any case", () => {
    const card = makeCard({ notes: "Referred by Sam", next_action: "Call the recruiter" });
    expect(matchesFilters(card, { query: "ANALYST lumen", waitingOnly: false })).toBe(true);
    expect(matchesFilters(card, { query: "sam", waitingOnly: false })).toBe(true);
    expect(matchesFilters(card, { query: "recruiter", waitingOnly: false })).toBe(true);
    expect(matchesFilters(card, { query: "analyst berlin", waitingOnly: false })).toBe(false);
  });

  it("can show only cards that wait for the user", () => {
    expect(matchesFilters(makeCard(), { query: "", waitingOnly: true })).toBe(false);
    expect(
      matchesFilters(makeCard({ waiting_for_you: true }), { query: "", waitingOnly: true }),
    ).toBe(true);
    expect(hasFilters(NO_FILTERS)).toBe(false);
    expect(hasFilters({ query: " ", waitingOnly: true })).toBe(true);
  });
});

describe("card labels", () => {
  it("shows the fit score with its band in words", () => {
    expect(fitLabel(makeCard())).toBeNull();
    expect(fitLabel(makeCard({ fit_score: 84, fit_band: "strong" }))).toBe("Fit 84 · strong");
    expect(fitLabel(makeCard({ fit_score: 0, fit_band: "weak" }))).toBe("Fit 0 · weak");
    expect(fitTone(makeCard({ fit_band: "partial" }))).toBe("amber");
    expect(fitTone(makeCard())).toBe("neutral");
  });

  it("names an employer that is not known yet", () => {
    expect(employerLabel(makeCard())).toBe("Lumen Health");
    expect(
      employerLabel(makeCard({ company: "Analysis not finished", company_known: false })),
    ).toBe("Employer not known yet");
  });

  it("says where a card or its stage came from", () => {
    expect(originHints(makeCard())).toEqual([]);
    expect(originHints(makeCard({ listing_id: 5 }))).toEqual(["From job search"]);
    expect(originHints(makeCard({ listing_id: 5, status_source: "gmail" }))).toEqual([
      "From job search",
      "Moved by Gmail tracking",
    ]);
    expect(originHints(makeCard({ status_source: "copilot" }))).toEqual(["Moved by copilot chat"]);
  });

  it("labels every source of a move", () => {
    expect(["manual", "copilot", "workflow", "discovery", "gmail"].map(sourceLabel)).toEqual([
      "You",
      "Copilot Chat (approved by you)",
      "Application workflow",
      "Job search",
      "Gmail tracking",
    ]);
    expect(sourceLabel("something-new")).toBe("something-new");
  });

  it("shows the next step with its date and flags an overdue one", () => {
    const today = new Date(2026, 11, 2);
    expect(nextAction(makeCard(), today)).toBeNull();
    expect(
      nextAction(makeCard({ next_action: "Call", next_action_date: "2026-12-12" }), today),
    ).toEqual({ text: "Call · due 12 Dec 2026", overdue: false });
    expect(
      nextAction(makeCard({ next_action: "Call", next_action_date: "2026-12-01" }), today),
    ).toEqual({ text: "Call · was due 1 Dec 2026", overdue: true });
    expect(nextAction(makeCard({ next_action_date: "2026-12-02" }), today)).toEqual({
      text: "Next step · due 2 Dec 2026",
      overdue: false,
    });
    expect(parseDay("not a date")).toBeNull();
  });

  it("offers every stage but the card's own as a move target", () => {
    expect(moveTargets(makeCard({ status: "applied" }))).toEqual([
      "saved",
      "interview",
      "offer",
      "rejected",
    ]);
  });
});

describe("moves", () => {
  it("moves the card to the new column at once", () => {
    const next = applyTransition(makeBoard(cards), makeTransition());
    const byStatus = Object.fromEntries(
      next.columns.map((column) => [column.status, column.cards.map((card) => card.id)]),
    );
    expect(byStatus.saved).toEqual([]);
    expect(byStatus.applied).toEqual([1, 2]);
    expect(next.columns.find((column) => column.status === "applied")?.cards[0]?.status).toBe(
      "applied",
    );
  });

  it("leaves the board alone when the server did not apply the move", () => {
    const board = makeBoard(cards);
    expect(applyTransition(board, makeTransition({ applied: false }))).toBe(board);
    expect(applyTransition(board, makeTransition({ job_id: 99 }))).toBe(board);
  });

  it("describes a move, an undo and a move that was not applied", () => {
    const moved = noticeFor("Data Analyst", makeTransition());
    expect(moved).toMatchObject({ kind: "moved", eventId: 11, to: "applied" });
    expect(noticeText(moved)).toBe("Moved “Data Analyst” from Saved to Applied.");

    const undone = noticeFor(
      "Data Analyst",
      makeTransition({ from_status: "applied", to_status: "saved", reason: "Move undone." }),
      true,
    );
    expect(noticeText(undone)).toBe("Move undone. “Data Analyst” is back in Saved.");

    const skipped = noticeFor(
      "Data Analyst",
      makeTransition({
        applied: false,
        reason: "The card is already in this stage.",
        event_id: null,
      }),
    );
    expect(skipped.kind).toBe("skipped");
    expect(noticeText(skipped)).toBe(
      "“Data Analyst” was not moved. The card is already in this stage.",
    );
    expect(describeMove({ from_status: "saved", to_status: "interview" })).toBe(
      "Saved → Interview",
    );
  });
});

describe("card anatomy", () => {
  const NOW = new Date("2026-12-13T09:00:00Z");

  it("writes where the job is, and nothing when that is unknown", () => {
    expect(whereLabel(makeCard({ location: "Berlin", work_mode: "hybrid" }))).toBe(
      "Berlin · Hybrid",
    );
    expect(whereLabel(makeCard({ location: "Berlin", work_mode: "onsite" }))).toBe(
      "Berlin · On-site",
    );
    expect(whereLabel(makeCard({ location: null, work_mode: "remote" }))).toBe("Remote");
    expect(whereLabel(makeCard({ location: " Hamburg ", work_mode: "unknown" }))).toBe("Hamburg");
    expect(whereLabel(makeCard({ location: "", work_mode: "unknown" }))).toBeNull();
  });

  it("dates a card by the day it reached its stage", () => {
    const saved = makeCard({ created_at: "2026-12-12T10:00:00Z" });
    expect(dateLine(saved, NOW, "UTC")).toBe("Saved Dec 12");
    const applied = makeCard({
      status: "applied",
      applied_at: "2026-12-09T12:00:00Z",
      status_changed_at: "2026-12-11T08:00:00Z",
    });
    expect(stageDate(applied)?.toISOString()).toBe("2026-12-09T12:00:00.000Z");
    expect(dateLine(applied, NOW, "UTC")).toBe("Applied Dec 9");
    const closed = makeCard({ status: "rejected", status_changed_at: "2025-11-30T10:00:00Z" });
    expect(dateLine(closed, NOW, "UTC")).toBe("Closed Nov 30, 2025");
    expect(dateLine(makeCard({ created_at: null }), NOW)).toBeNull();
  });

  it("formats dates like the mockup and times on a 24-hour clock in the user's zone", () => {
    const at = new Date("2026-12-18T13:30:00Z");
    expect(formatShortDate(at, NOW, "UTC")).toBe("Dec 18");
    expect(formatTime(at, "UTC")).toBe("13:30");
    expect(formatTime(at, "Europe/Berlin")).toBe("14:30");
    expect(formatTime(at, "America/New_York")).toBe("08:30");
  });

  it("shows the next step's time only when one was set", () => {
    const timed = dueLine(
      makeCard({
        next_action: "Technical interview",
        next_action_date: "2026-12-18",
        next_action_at: "2026-12-18T13:30:00Z",
      }),
      NOW,
      "Europe/Berlin",
    );
    expect(timed).toMatchObject({
      when: "Dec 18 · 14:30",
      action: "Technical interview",
      overdue: false,
    });
    const dayOnly = dueLine(makeCard({ next_action_date: "2026-12-20" }), NOW);
    expect(dayOnly).toMatchObject({ when: "Dec 20", action: null, overdue: false });
    expect(dueLine(makeCard({ next_action_date: "2026-12-01" }), NOW)?.overdue).toBe(true);
    expect(dueLine(makeCard({ next_action: "Call back" }), NOW)).toBeNull();
  });
});

describe("sorting", () => {
  const list = [
    makeCard({ id: 1, company: "kontor Bank", created_at: "2026-12-01T00:00:00Z" }),
    makeCard({
      id: 2,
      company: "Alpenglow",
      status: "applied",
      applied_at: "2026-12-10T00:00:00Z",
      created_at: "2026-12-02T00:00:00Z",
    }),
    makeCard({ id: 3, company: "Zephyr", created_at: "2026-12-05T00:00:00Z" }),
    makeCard({
      id: 4,
      company: "Unknown",
      company_known: false,
      created_at: "2026-12-03T00:00:00Z",
    }),
  ];
  const ids = (sorted: { id: number }[]) => sorted.map((card) => card.id);

  it("puts the newest stage change first by default", () => {
    expect(ids(sortCards(list, DEFAULT_SORT))).toEqual([2, 3, 4, 1]);
  });

  it("sorts by company A to Z, ignoring case, with unknown employers last either way", () => {
    expect(ids(sortCards(list, { key: "company", direction: "asc" }))).toEqual([2, 1, 3, 4]);
    expect(ids(sortCards(list, { key: "company", direction: "desc" }))).toEqual([3, 1, 2, 4]);
  });

  it("sorts by the date added and by stage", () => {
    expect(ids(sortCards(list, { key: "created", direction: "desc" }))).toEqual([3, 4, 2, 1]);
    expect(ids(sortCards(list, { key: "stage", direction: "desc" }))[0]).toBe(2);
  });

  it("starts dates newest first and text A to Z", () => {
    expect(firstDirection("stage_date")).toBe("desc");
    expect(firstDirection("created")).toBe("desc");
    expect(firstDirection("company")).toBe("asc");
    expect(firstDirection("next")).toBe("asc");
  });

  it("groups and sorts in one step", () => {
    const columns = groupBoard(makeBoard(list), NO_FILTERS, { key: "company", direction: "asc" });
    expect(ids(columns[0]?.cards ?? [])).toEqual([1, 3, 4]);
  });
});

describe("view and preferences", () => {
  it("reads the view from the address, Board by default", () => {
    expect(viewFromParam("list")).toBe("list");
    expect(viewFromParam(null)).toBe("board");
    expect(viewFromParam("kanban")).toBe("board");
  });

  it("keeps the Closed column's state per user", () => {
    expect(closedColumnKey(7)).toBe("jc:board:u7:closed-open");
  });
});
