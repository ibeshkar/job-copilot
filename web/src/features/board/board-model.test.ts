import { describe, expect, it } from "vitest";

import {
  applyTransition,
  countShown,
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
      "Copilot chat (approved by you)",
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
