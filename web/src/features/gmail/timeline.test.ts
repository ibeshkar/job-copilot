import { describe, expect, it } from "vitest";

import { makeBoard, makeCard, makeEvidence, makeMove } from "./test-utils";
import { activeMoveCount, buildTimeline, cardsById, undoState } from "./timeline";

describe("undoState", () => {
  it("is available for the card's most recent move", () => {
    expect(undoState({ undone: false, can_undo: true })).toBe("available");
  });

  it("is undone once it was undone, whatever can_undo says", () => {
    expect(undoState({ undone: true, can_undo: false })).toBe("undone");
    expect(undoState({ undone: true, can_undo: true })).toBe("undone");
  });

  it("is superseded when a newer move or a manual change came after it", () => {
    expect(undoState({ undone: false, can_undo: false })).toBe("superseded");
  });
});

describe("buildTimeline", () => {
  const cards = cardsById(makeBoard([makeCard({ id: 1 })]).columns);

  it("keeps messages that moved or were linked to a card, newest email first", () => {
    const items = [
      makeEvidence({
        id: 1,
        message_id: "old",
        date: "2026-09-13T09:12:00Z",
        move: makeMove({ evidence_at: "2026-09-13T09:12:00Z", event_id: 1 }),
      }),
      makeEvidence({ id: 2, message_id: "new", date: "2026-11-20T10:30:00Z" }),
      makeEvidence({
        id: 3,
        message_id: "linked",
        date: "2026-10-01T08:00:00Z",
        outcome: "linked",
        move: null,
      }),
      makeEvidence({ id: 4, message_id: "queued", outcome: "review", job_id: null, move: null }),
      makeEvidence({
        id: 5,
        message_id: "dismissed",
        outcome: "dismissed",
        job_id: null,
        move: null,
      }),
      makeEvidence({ id: 6, message_id: "pending", outcome: "pending", job_id: null, move: null }),
    ];
    const entries = buildTimeline(items, cards);
    expect(entries.map((entry) => entry.evidence.message_id)).toEqual(["new", "linked", "old"]);
  });

  it("names the card as the board does and carries the move", () => {
    const [entry] = buildTimeline([makeEvidence()], cards);
    expect(entry).toMatchObject({
      jobId: 1,
      cardTitle: "Machine Learning Engineer — Nordlicht Robotics",
      cardExists: true,
      undo: "available",
    });
    expect(entry?.move).toMatchObject({
      from_status: "applied",
      to_status: "interview",
      source_ref: "gmail:m020",
    });
  });

  it("falls back to the email's role and employer when the card is gone", () => {
    const [entry] = buildTimeline([makeEvidence({ job_id: 99 })], cards);
    expect(entry?.cardExists).toBe(false);
    expect(entry?.cardTitle).toBe("Machine Learning Engineer — Nordlicht Robotics");
    const [nameless] = buildTimeline([makeEvidence({ job_id: 99, role: null, employer: null })]);
    expect(nameless?.cardTitle).toBe("A card");
  });

  it("a linked message has no move and no undo", () => {
    const [entry] = buildTimeline([makeEvidence({ outcome: "linked", move: null })], cards);
    expect(entry?.move).toBeNull();
    expect(entry?.undo).toBeNull();
  });

  it("counts the moves that are still in effect", () => {
    const entries = buildTimeline(
      [
        makeEvidence({ id: 1 }),
        makeEvidence({ id: 2, move: makeMove({ undone: true, can_undo: false }) }),
        makeEvidence({ id: 3, outcome: "linked", move: null }),
      ],
      cards,
    );
    expect(activeMoveCount(entries)).toBe(1);
  });
});

describe("cardsById", () => {
  it("indexes the board's cards and survives a missing board", () => {
    const map = cardsById(
      makeBoard([makeCard({ id: 1 }), makeCard({ id: 2, status: "applied" })]).columns,
    );
    expect([...map.keys()].sort()).toEqual([1, 2]);
    expect(cardsById(undefined).size).toBe(0);
  });
});
