import { describe, expect, it } from "vitest";

import { groupPreview, previewGroupOf, previewIsEmpty, unrelatedCount } from "./preview";
import { makePreview, makePreviewRow } from "./test-utils";

const rows = [
  makePreviewRow({ message_id: "create", proposed_action: "create_card" }),
  makePreviewRow({ message_id: "link-new", proposed_action: "move_card", job_id: null }),
  makePreviewRow({ message_id: "link-existing", proposed_action: "move_card", job_id: 12 }),
  makePreviewRow({ message_id: "review", proposed_action: "review" }),
  makePreviewRow({ message_id: "alert", proposed_action: "discovery", kind: "job_alert" }),
  makePreviewRow({
    message_id: "recruiter",
    proposed_action: "ignore",
    kind: "recruiter_outreach",
  }),
];

function ids(groups: ReturnType<typeof groupPreview>) {
  return Object.fromEntries(
    groups.map((group) => [group.key, group.rows.map((row) => row.message_id)]),
  );
}

describe("groupPreview", () => {
  it("groups by what the import would do, in a fixed order", () => {
    const groups = groupPreview(rows);
    expect(groups.map((group) => group.key)).toEqual(["create", "link", "review", "left_out"]);
    expect(ids(groups)).toEqual({
      create: ["create"],
      link: ["link-new", "link-existing"],
      review: ["review"],
      left_out: ["alert", "recruiter"],
    });
  });

  it("names the groups for the user", () => {
    expect(groupPreview(rows).map((group) => group.title)).toEqual([
      "New cards",
      "Linked to a card",
      "Needs your review",
      "Not imported",
    ]);
    const leftOut = groupPreview(rows)[3];
    expect(leftOut?.description).toContain("Job alerts belong to job discovery");
    expect(leftOut?.description).toContain("recruiter's interest alone is not an application");
  });

  it("keeps every group, also the empty ones", () => {
    const groups = groupPreview([]);
    expect(groups).toHaveLength(4);
    expect(groups.every((group) => group.rows.length === 0)).toBe(true);
  });

  it("with card creation off, past applications without a card go to review", () => {
    const groups = groupPreview(rows, { createCards: false });
    expect(ids(groups)).toEqual({
      create: [],
      // Only the message for a card that already exists is still linked.
      link: ["link-existing"],
      review: ["create", "link-new", "review"],
      left_out: ["alert", "recruiter"],
    });
    expect(groups[2]?.description).toContain("Card creation is switched off");
  });

  it("previewGroupOf defaults to card creation on", () => {
    expect(previewGroupOf(makePreviewRow({ proposed_action: "create_card" }))).toBe("create");
  });
});

describe("unrelatedCount and previewIsEmpty", () => {
  it("counts the messages that were looked at but have no row", () => {
    expect(unrelatedCount(makePreview({ rows, scanned: 10, already_imported: 1 }))).toBe(3);
  });

  it("never goes below zero", () => {
    expect(unrelatedCount(makePreview({ rows, scanned: 2 }))).toBe(0);
  });

  it("knows an empty preview", () => {
    expect(previewIsEmpty(makePreview({ rows: [] }))).toBe(true);
    expect(previewIsEmpty(makePreview({ rows }))).toBe(false);
  });
});
