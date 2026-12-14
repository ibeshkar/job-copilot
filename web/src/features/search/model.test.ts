import { describe, expect, it } from "vitest";

import type { SearchGroup } from "./api";
import { fold, matchingActions, paletteSections, resultText, safeHref, searchable } from "./model";

const GROUPS: SearchGroup[] = [
  {
    type: "job",
    label: "Applications",
    results: [
      {
        type: "job",
        id: "3",
        label: "Data Engineer",
        secondary: "Müller Analytics · Interview",
        href: "/board/3",
        company: "Müller Analytics",
        company_domain: null,
      },
    ],
  },
  {
    type: "chat",
    label: "Chats",
    results: [
      {
        type: "chat",
        id: "chat-1",
        label: "Salary for the data role",
        secondary: "Chat · 14 Dec 2026",
        href: "/chat?thread=chat-1",
      },
    ],
  },
];

describe("search model", () => {
  it("folds case and accents like the server", () => {
    expect(fold("  Café  KÖLN ")).toBe("cafe koln");
  });

  it("lists every action without a query and filters them by name or keyword", () => {
    expect(matchingActions("").map((a) => a.label)).toEqual([
      "Add job",
      "Upload CV",
      "Sync Gmail",
      "New chat",
      "Find jobs",
    ]);
    expect(matchingActions("mail").map((a) => a.id)).toEqual(["sync-gmail"]);
    expect(matchingActions("resume").map((a) => a.id)).toEqual(["upload-cv"]);
    expect(matchingActions("zzz")).toEqual([]);
  });

  it("asks the server from two characters", () => {
    expect(searchable("d")).toBe(false);
    expect(searchable(" d ")).toBe(false);
    expect(searchable("da")).toBe(true);
  });

  it("puts the user's data first, then the matching actions, numbered in screen order", () => {
    const sections = paletteSections("data", GROUPS);
    expect(sections.map((s) => s.label)).toEqual(["Applications", "Chats"]);
    expect(sections.flatMap((s) => s.entries.map((e) => e.index))).toEqual([0, 1]);

    const withActions = paletteSections("job", GROUPS);
    expect(withActions.map((s) => s.key)).toEqual(["job", "chat", "actions"]);
    expect(withActions[2]!.entries.map((e) => (e.kind === "action" ? e.action.id : ""))).toEqual([
      "add-job",
      "find-jobs",
    ]);
    expect(withActions.flatMap((s) => s.entries.map((e) => e.index))).toEqual([0, 1, 2, 3]);

    // No query: only the actions, even if older results are at hand.
    expect(paletteSections("", GROUPS).map((s) => s.key)).toEqual(["actions"]);
  });

  it("cleans result text and opens only paths on this site", () => {
    const cleaned = resultText({ ...GROUPS[0]!.results[0]!, label: "Data‮ Engineer" });
    expect(cleaned.label).toBe("Data Engineer");
    expect(safeHref("/board/3")).toBe("/board/3");
    expect(safeHref("https://evil.example")).toBe("/overview");
    expect(safeHref("//evil.example")).toBe("/overview");
  });
});
