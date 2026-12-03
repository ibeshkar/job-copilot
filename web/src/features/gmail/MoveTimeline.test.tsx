import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { MoveTimeline, TIMELINE_INITIAL_ENTRIES } from "./MoveTimeline";
import { makeBoard, makeCard, makeEvidence, makeMove, mockApi, P, type Routes } from "./test-utils";
import type { GmailEvidence } from "./types";

function timelineRoutes(items: GmailEvidence[]): Routes {
  return {
    GET: {
      [P.evidence]: { items, total: items.length },
      [P.board]: makeBoard([makeCard({ id: 1 })]),
    },
    POST: {},
  };
}

const entries = () => screen.getAllByTestId("gmail-timeline-entry");

describe("<MoveTimeline>", () => {
  it("shows the card, previous stage -> new stage, the email's date, the source and the reason", async () => {
    mockApi(timelineRoutes([makeEvidence()]));
    renderWithProviders(<MoveTimeline />);

    const entry = await screen.findByTestId("gmail-timeline-entry");
    const card = within(entry).getByRole("link", {
      name: "Machine Learning Engineer — Nordlicht Robotics",
    });
    expect(card).toHaveAttribute("href", "/board?job=1");
    const change = within(entry).getByTestId("stage-change");
    expect(change).toHaveAttribute("data-from", "applied");
    expect(change).toHaveAttribute("data-to", "interview");
    expect(change).toHaveTextContent(/from\s*Applied\s*to\s*Interview/);
    expect(within(entry).getByTestId("gmail-move-date").querySelector("time")).toHaveAttribute(
      "datetime",
      "2026-11-20T10:30:00Z",
    );
    expect(within(entry).getByTestId("gmail-move-source")).toHaveTextContent("gmail:m020");
    expect(within(entry).getByTestId("gmail-move-reason")).toHaveTextContent(
      "Interview invitation from Nordlicht Robotics, 2026-11-20 (same email thread)",
    );
    expect(
      within(entry).getByText(
        "Einladung zum Vorstellungsgespräch – Machine Learning Engineer (NR-2041)",
      ),
    ).toBeVisible();
    expect(within(entry).getByText("NR-2041")).toBeVisible();
    expect(within(entry).getByText("Fixture data")).toBeVisible();
  });

  it("states that silence is never a rejection and recruiter interest never an application", async () => {
    mockApi(timelineRoutes([]));
    renderWithProviders(<MoveTimeline />);
    expect(await screen.findByText("No email has changed a card yet.")).toBeVisible();
    const note = screen.getByTestId("gmail-never-inferred");
    expect(note).toHaveTextContent("Silence is never treated as a rejection");
    expect(note).toHaveTextContent("a recruiter's interest alone never creates an application");
  });

  it("undo asks first, calls the API for that move, and shows it as undone afterwards", async () => {
    const user = userEvent.setup();
    const routes = timelineRoutes([makeEvidence()]);
    routes.POST![P.undo] = () => {
      routes.GET![P.evidence] = {
        items: [makeEvidence({ move: makeMove({ undone: true, can_undo: false }) })],
        total: 1,
      };
      return {
        job_id: 1,
        event_id: 7,
        from_status: "interview",
        to_status: "applied",
        message: "Undone: the card is back in applied.",
      };
    };
    const api = mockApi(routes);
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    expect(entry).toHaveAttribute("data-undo", "available");

    await user.click(
      within(entry).getByRole("button", {
        name: "Undo the move of Machine Learning Engineer — Nordlicht Robotics to Interview",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Undo this move?" });
    expect(dialog).toHaveTextContent("goes back from Interview to Applied");
    expect(dialog).toHaveTextContent("the same email will not move the card again");
    // Nothing happened yet: the question comes first.
    expect(api.to("POST", P.undo)).toHaveLength(0);

    await user.click(within(dialog).getByRole("button", { name: "Undo the move" }));
    await waitFor(() => expect(api.to("POST", P.undo)).toHaveLength(1));
    expect(api.to("POST", P.undo)[0]?.init.params?.path).toEqual({ event_id: 7 });

    await waitFor(() =>
      expect(screen.getByTestId("gmail-timeline-entry")).toHaveAttribute("data-undo", "undone"),
    );
    expect(screen.getByTestId("gmail-move-undone")).toHaveTextContent(
      "Undone. The card went back to Applied",
    );
    expect(screen.queryByRole("button", { name: /Undo the move of/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("gmail-undo-outcome")).toHaveTextContent(
      "Undone: the card is back in applied.",
    );
  });

  it("cancelling the question changes nothing", async () => {
    const user = userEvent.setup();
    const api = mockApi(timelineRoutes([makeEvidence()]));
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    await user.click(within(entry).getByRole("button", { name: /Undo the move of/ }));
    const dialog = await screen.findByRole("dialog", { name: "Undo this move?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(api.to("POST", P.undo)).toHaveLength(0);
    expect(screen.getByTestId("gmail-timeline-entry")).toHaveAttribute("data-undo", "available");
  });

  it("hides Undo when the move is no longer the card's latest, and says why", async () => {
    mockApi(timelineRoutes([makeEvidence({ move: makeMove({ can_undo: false, undone: false }) })]));
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    expect(entry).toHaveAttribute("data-undo", "superseded");
    expect(within(entry).queryByRole("button", { name: /Undo/ })).not.toBeInTheDocument();
    expect(within(entry).getByTestId("gmail-move-no-undo")).toHaveTextContent(
      "only a card's most recent move can be undone",
    );
    expect(within(entry).getByTestId("gmail-move-no-undo")).toHaveTextContent(
      "a change you made yourself",
    );
  });

  it("keeps the dialog open with the server's message when the undo is refused", async () => {
    const user = userEvent.setup();
    const routes = timelineRoutes([makeEvidence()]);
    routes.POST![P.undo] = () => {
      throw apiError(400, {
        code: "invalid_input",
        message: "Only the card's most recent move can be undone.",
      });
    };
    mockApi(routes);
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    await user.click(within(entry).getByRole("button", { name: /Undo the move of/ }));
    const dialog = await screen.findByRole("dialog", { name: "Undo this move?" });
    await user.click(within(dialog).getByRole("button", { name: "Undo the move" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Only the card's most recent move can be undone.",
    );
  });

  it("shows a linked message that did not move the card, with the reason", async () => {
    mockApi(
      timelineRoutes([
        makeEvidence({
          outcome: "linked",
          outcome_reason:
            "You changed this card after the message was sent, so your change is kept.",
          move: null,
        }),
      ]),
    );
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    expect(within(entry).getByText("Linked, not moved")).toBeVisible();
    expect(
      within(entry).getByText(
        "You changed this card after the message was sent, so your change is kept.",
      ),
    ).toBeVisible();
    expect(within(entry).queryByTestId("stage-change")).not.toBeInTheDocument();
    expect(within(entry).queryByRole("button", { name: /Undo/ })).not.toBeInTheDocument();
  });

  it("marks a card the import created and leaves messages still in review out", async () => {
    mockApi(
      timelineRoutes([
        makeEvidence({
          id: 1,
          message_id: "m001",
          created_card: true,
          move: makeMove({
            event_id: 1,
            from_status: "saved",
            to_status: "applied",
            source_ref: "gmail:m001",
          }),
        }),
        makeEvidence({ id: 2, message_id: "m021", outcome: "review", job_id: null, move: null }),
      ]),
    );
    renderWithProviders(<MoveTimeline />);
    const entry = await screen.findByTestId("gmail-timeline-entry");
    expect(entries()).toHaveLength(1);
    expect(within(entry).getByText("New card, moved")).toBeVisible();
    expect(within(entry).getByTestId("stage-change")).toHaveAttribute("data-from", "saved");
  });

  it("shows the newest changes first and the rest on request", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: TIMELINE_INITIAL_ENTRIES + 3 }, (_, index) =>
      makeEvidence({
        id: index + 1,
        message_id: `m${index}`,
        date: `2026-11-${String(index + 1).padStart(2, "0")}T10:00:00Z`,
        move: makeMove({
          event_id: index + 1,
          evidence_at: `2026-11-${String(index + 1).padStart(2, "0")}T10:00:00Z`,
          can_undo: false,
        }),
      }),
    );
    mockApi(timelineRoutes(many));
    renderWithProviders(<MoveTimeline />);
    await screen.findAllByTestId("gmail-timeline-entry");
    expect(entries()).toHaveLength(TIMELINE_INITIAL_ENTRIES);
    expect(entries()[0]).toHaveAttribute("data-message-id", `m${many.length - 1}`);

    await user.click(screen.getByRole("button", { name: `Show all ${many.length} changes` }));
    expect(entries()).toHaveLength(many.length);
  });
});
