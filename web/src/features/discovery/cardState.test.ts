import { describe, expect, it } from "vitest";

import { replaceListing } from "./api";
import { cvReviewHref, deriveCardState } from "./cardState";
import { makeListing, makeSearchPage } from "./testData";
import type { Listing } from "./types";

function withActions(actions: Partial<Listing["actions"]>, overrides: Partial<Listing> = {}) {
  const base = makeListing(overrides);
  return { ...base, actions: { ...base.actions, ...actions } };
}

describe("deriveCardState: opening a link is never an application", () => {
  it("starts with nothing done and nothing on the board", () => {
    expect(deriveCardState(makeListing())).toMatchObject({
      onBoard: false,
      stage: null,
      jobId: null,
      applyStep: "not_started",
      canOpenOriginal: true,
      canOpenApplyLink: true,
      canConfirmApplied: true,
    });
  });

  it("opening the application link without a board card is 'link opened', not applied", () => {
    const state = deriveCardState(withActions({ apply_link_opened_at: "2026-12-01T19:00:00Z" }));
    expect(state.applyStep).toBe("link_opened");
    expect(state.onBoard).toBe(false);
    expect(state.canConfirmApplied).toBe(true);
  });

  it("a saved card whose application link was opened stays Saved", () => {
    const state = deriveCardState(
      withActions({
        saved_job_id: 4,
        saved_at: "2026-12-01T18:59:00Z",
        apply_link_opened_at: "2026-12-01T19:00:00Z",
        opened_at: "2026-12-01T18:58:00Z",
        board_status: "saved",
      }),
    );
    expect(state).toMatchObject({
      onBoard: true,
      stage: "saved",
      jobId: 4,
      applyStep: "link_opened",
      canConfirmApplied: true,
    });
  });

  it("only the board card's column says applied", () => {
    const applied = deriveCardState(
      withActions({
        saved_job_id: 4,
        apply_link_opened_at: "2026-12-01T19:00:00Z",
        applied_confirmed_at: "2026-12-01T19:05:00Z",
        board_status: "applied",
      }),
    );
    expect(applied).toMatchObject({
      stage: "applied",
      applyStep: "applied",
      canConfirmApplied: false,
    });

    // Moved on by the mailbox sync or by hand: still "applied" for this card's purposes.
    expect(
      deriveCardState(withActions({ saved_job_id: 4, board_status: "interview" })).applyStep,
    ).toBe("applied");
  });

  it("an earlier confirmation does not count once the card was moved back or removed", () => {
    const movedBack = deriveCardState(
      withActions({
        saved_job_id: 4,
        applied_confirmed_at: "2026-12-01T19:05:00Z",
        board_status: "saved",
      }),
    );
    expect(movedBack).toMatchObject({ applyStep: "not_started", canConfirmApplied: true });

    const removed = deriveCardState(
      withActions({ applied_confirmed_at: "2026-12-01T19:05:00Z", board_status: null }),
    );
    expect(removed).toMatchObject({ onBoard: false, jobId: null, applyStep: "not_started" });
  });

  it("offers no link the server did not validate", () => {
    const rejected = deriveCardState(
      makeListing({ link_status: "rejected", original_url: null, apply_url: null }),
    );
    expect(rejected).toMatchObject({ canOpenOriginal: false, canOpenApplyLink: false });

    // A manual entry with only an application link.
    const applyOnly = deriveCardState(
      makeListing({
        link_status: "missing",
        original_url: null,
        apply_url: "https://jobs.example.com/apply/1",
      }),
    );
    expect(applyOnly).toMatchObject({ canOpenOriginal: false, canOpenApplyLink: true });
  });

  it("keeps a board column this app does not know as 'on the board' without inventing a stage", () => {
    const state = deriveCardState(withActions({ saved_job_id: 9, board_status: "archived" }));
    expect(state).toMatchObject({ onBoard: true, stage: null, applyStep: "not_started" });
  });
});

describe("cvReviewHref", () => {
  it("links to the ATS CV review with the listing, and the board job once it exists", () => {
    expect(cvReviewHref(12, null)).toBe("/cv?listing=12");
    expect(cvReviewHref(12, 4)).toBe("/cv?listing=12&job=4");
  });
});

describe("replaceListing", () => {
  const updated = withActions({ saved_job_id: 4, board_status: "saved" });

  it("replaces the listing in a cached search page and in a page of stored listings", () => {
    const page = makeSearchPage();
    const next = replaceListing(page, updated) as typeof page;
    expect(next.results[0]?.listing.actions.board_status).toBe("saved");
    expect(next.results[0]?.matched).toEqual(page.results[0]?.matched);

    const stored = {
      items: [makeListing(), makeListing({ id: 2 })],
      total: 2,
      page: 1,
      page_size: 20,
      pages: 1,
    };
    const nextStored = replaceListing(stored, updated) as typeof stored;
    expect(nextStored.items[0]?.actions.board_status).toBe("saved");
    expect(nextStored.items[1]).toBe(stored.items[1]);
  });

  it("keeps a detail's description and leaves unrelated data alone", () => {
    const detail = { ...makeListing(), description: "Full text" };
    expect(replaceListing(detail, updated)).toMatchObject({
      description: "Full text",
      actions: { board_status: "saved" },
    });
    const other = makeSearchPage({ results: [] });
    expect(replaceListing(other, updated)).toBe(other);
    const summaries = [{ id: 1, query: "x" }];
    expect(replaceListing(summaries, updated)).toBe(summaries);
    expect(replaceListing(undefined, updated)).toBeUndefined();
  });
});
