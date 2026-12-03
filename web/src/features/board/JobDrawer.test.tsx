import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Schemas } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import { JobDrawer, type JobDrawerProps } from "./JobDrawer";
import {
  callsTo,
  makeCard,
  makeTransition,
  renderSignedIn,
  serveApi,
  type FakeHandler,
} from "./testing";

type Event = Schemas["BoardEventOut"];

const CARD = makeCard({
  id: 3,
  title: "Data Analyst",
  company: "Lumen Health",
  url: "https://example.com/jobs/3",
});

function event(overrides: Partial<Event>): Event {
  return {
    id: 1,
    job_id: 3,
    from_status: "saved",
    to_status: "applied",
    source: "manual",
    source_ref: null,
    evidence_at: null,
    reason: "Moved by you",
    created_at: "2026-12-01T09:30:00Z",
    undone: false,
    can_undo: false,
    ...overrides,
  };
}

const HISTORY: Event[] = [
  event({
    id: 2,
    from_status: "applied",
    to_status: "interview",
    source: "gmail",
    reason: "Interview invitation from Lumen Health",
    evidence_at: "2026-12-01T12:00:00Z",
    can_undo: true,
  }),
  event({ id: 1, undone: true }),
];

function detail(overrides: Partial<Schemas["JobDetail"]> = {}): Schemas["JobDetail"] {
  return {
    ...CARD,
    raw_text: "",
    posting: {
      title: "Data Analyst",
      company: "Lumen Health",
      location: "Berlin, Germany",
      remote_policy: "hybrid",
      seniority: "unknown",
      language_requirements: [],
      visa_sponsorship: "unknown",
      salary_range: null,
      summary: "",
      source_url: null,
    },
    ...overrides,
  };
}

function setup(routes: Record<string, FakeHandler> = {}, props: Partial<JobDrawerProps> = {}) {
  const handlers = {
    onClose: vi.fn(),
    onUndo: vi.fn(),
    onApplied: vi.fn(),
    onDeleted: vi.fn(),
  };
  const calls = serveApi({
    "GET /api/v1/jobs/{job_id}": () => detail(),
    "GET /api/v1/jobs/{job_id}/history": () => HISTORY,
    "GET /api/v1/jobs/{job_id}/drafts": () => [],
    "GET /api/v1/jobs/board": () => ({ columns: [], total: 0 }),
    ...routes,
  });
  renderSignedIn(
    <JobDrawer card={CARD} undoingEventId={null} undoError={null} {...handlers} {...props} />,
  );
  return { calls, ...handlers };
}

describe("JobDrawer", () => {
  it("shows the posting's facts and links to the job and the posting", async () => {
    setup();
    const drawer = await screen.findByTestId("job-drawer");
    expect(within(drawer).getByRole("link", { name: "Open job" })).toHaveAttribute(
      "href",
      "/board/3",
    );
    expect(await within(drawer).findByText("Berlin, Germany")).toBeInTheDocument();
    expect(within(drawer).getByText("hybrid")).toBeInTheDocument();
    // "unknown" values are left out instead of shown as facts.
    expect(within(drawer).queryByText("Seniority")).not.toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: /Open the posting/ })).toHaveAttribute(
      "href",
      "https://example.com/jobs/3",
    );
  });

  it("lists every move with its source, date and reason, and offers Undo for the latest", async () => {
    const { onUndo } = setup();
    const items = await screen.findAllByTestId("history-event");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Applied → Interview");
    expect(items[0]).toHaveTextContent("By: Gmail tracking");
    expect(items[0]).toHaveTextContent("Interview invitation from Lumen Health");
    expect(items[0]).toHaveTextContent("evidence from");
    expect(items[1]).toHaveTextContent("Saved → Applied (undone)");
    expect(items[1]).toHaveTextContent("By: You");
    expect(within(items[1] as HTMLElement).queryByRole("button")).not.toBeInTheDocument();

    await userEvent.click(
      within(items[0] as HTMLElement).getByRole("button", {
        name: "Undo the move Applied → Interview",
      }),
    );
    expect(onUndo).toHaveBeenCalledWith(
      expect.objectContaining({ id: 3, title: "Data Analyst" }),
      expect.objectContaining({ id: 2 }),
    );
  });

  it("saves the next step, its date and the notes, and shows the server's warning", async () => {
    const { calls } = setup({
      // Like the real API, a save produces a new revision (updated_at changes).
      "PATCH /api/v1/jobs/{job_id}": ({ body }) => ({
        job: detail({
          ...(body as Partial<Schemas["JobDetail"]>),
          updated_at: "2026-12-02T09:30:00Z",
        }),
        warnings: ["The due date 01 Jan 2020 is in the past. Saved anyway."],
      }),
    });
    await userEvent.type(
      await screen.findByRole("textbox", { name: /Next step/ }),
      "Call Ms Weber",
    );
    await userEvent.type(screen.getByLabelText("Due date"), "2020-01-01");
    await userEvent.type(screen.getByRole("textbox", { name: /Notes/ }), "Referred by Sam");
    await userEvent.click(screen.getByRole("button", { name: "Save notes" }));

    await waitFor(() => expect(screen.getByTestId("notes-status")).toHaveTextContent("Saved."));
    expect(callsTo(calls, "PATCH", "/api/v1/jobs/{job_id}")[0]).toMatchObject({
      params: { path: { job_id: 3 } },
      body: {
        next_action: "Call Ms Weber",
        next_action_date: "2020-01-01",
        notes: "Referred by Sam",
      },
    });
    expect(screen.getByText(/is in the past\. Saved anyway\./)).toBeInTheDocument();
    // The form shows the saved revision, and still says so.
    expect(screen.getByRole("textbox", { name: /Notes/ })).toHaveValue("Referred by Sam");
    expect(screen.getByTestId("notes-status")).toHaveTextContent("Saved.");
  });

  it("without an approved letter explains how to mark the job as applied", async () => {
    setup();
    expect(await screen.findByText(/no approved cover letter yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /I applied with letter/ })).not.toBeInTheDocument();
  });

  it("marks as applied with the approved letter and shows a 409 plainly", async () => {
    const revision = {
      revision_id: "rev-2",
      version: 2,
      is_user_edited: true,
      approved: true,
      created_at: null,
      cv_bullets: [],
      cover_letter: {},
      provenance: {},
    };
    let fail = true;
    const { calls, onApplied } = setup({
      "GET /api/v1/jobs/{job_id}/drafts": () => [revision],
      "POST /api/v1/jobs/{job_id}/apply": () => {
        if (fail) {
          throw apiError(409, {
            code: "approval_required",
            message: "Please review and approve this version of the draft first.",
          });
        }
        return makeTransition({ job_id: 3 });
      },
    });
    const button = await screen.findByRole("button", { name: "I applied with letter version 2" });
    await userEvent.click(button);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Not marked as applied");
    expect(alert).toHaveTextContent("Please review and approve this version of the draft first.");
    expect(onApplied).not.toHaveBeenCalled();

    fail = false;
    await userEvent.click(button);
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
    expect(callsTo(calls, "POST", "/api/v1/jobs/{job_id}/apply")[1]?.body).toEqual({
      revision_id: "rev-2",
    });
  });

  it("deletes the job only after confirmation", async () => {
    const { calls, onDeleted } = setup({ "DELETE /api/v1/jobs/{job_id}": () => undefined });
    await userEvent.click(await screen.findByRole("button", { name: "Delete job Data Analyst" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete this job?" });
    expect(dialog).toHaveTextContent(
      "fit analysis, drafts, notes, interview practice and research",
    );
    expect(callsTo(calls, "DELETE", "/api/v1/jobs/{job_id}")).toHaveLength(0);

    await userEvent.click(within(dialog).getByRole("button", { name: "Delete job" }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith(CARD));
    expect(callsTo(calls, "DELETE", "/api/v1/jobs/{job_id}")[0]?.params).toEqual({
      path: { job_id: 3 },
    });
  });
});
