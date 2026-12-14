import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { StageTimeline, type TimelineMove } from "./StageTimeline";

const MOVES: TimelineMove[] = [
  {
    id: 3,
    from_status: "applied",
    to_status: "interview",
    source: "gmail",
    reason: "Interview invitation <b>from</b> Nordlicht",
    created_at: "2026-12-12T09:00:00Z",
    evidence_at: "2026-12-12T08:30:00Z",
    undone: false,
    can_undo: true,
  },
  {
    id: 2,
    from_status: "saved",
    to_status: "applied",
    source: "manual",
    reason: "",
    created_at: "2026-12-10T09:00:00Z",
    undone: true,
    can_undo: false,
  },
];

describe("<StageTimeline>", () => {
  it("lists moves newest first with their source, and Undo only on the latest", async () => {
    const user = userEvent.setup();
    const onUndo = vi.fn();
    renderWithProviders(<StageTimeline moves={MOVES} onUndo={onUndo} />);
    const list = screen.getByRole("list", { name: "Card moves, newest first" });
    const items = within(list).getAllByTestId("timeline-move");
    expect(items[0]).toHaveTextContent("Applied→toInterview");
    expect(items[0]).toHaveTextContent("Gmail ·");
    expect(items[0]).toHaveTextContent("email from");
    // A reason is plain text, never markup.
    expect(items[0]).toHaveTextContent("Interview invitation <b>from</b> Nordlicht");
    expect(items[1]).toHaveTextContent("Undone");
    expect(items[1]).toHaveTextContent("You ·");
    expect(within(items[1]!).queryByRole("button")).not.toBeInTheDocument();
    await user.click(within(items[0]!).getByRole("button", { name: "Undo the move to Interview" }));
    expect(onUndo).toHaveBeenCalledWith(MOVES[0]);
  });
});
