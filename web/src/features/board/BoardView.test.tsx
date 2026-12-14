import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Schemas } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import { makeStatus } from "../gmail/test-utils";

import { BOARD_COLUMNS_QUERY, BoardView } from "./BoardView";
import {
  callsTo,
  makeBoard,
  makeCard,
  makeOnboarding,
  makeTransition,
  renderSignedIn,
  serveApi,
  type FakeHandler,
} from "./testing";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() };
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/board",
  useSearchParams: () => search,
}));

type Card = Schemas["JobCard"];

const MOVE = "/api/v1/jobs/{job_id}/move";
const UNDO = "/api/v1/jobs/{job_id}/history/{event_id}/undo";

function setWide(wide: boolean): void {
  window.matchMedia = ((query: string) => ({
    matches: wide && query === BOARD_COLUMNS_QUERY,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}

/** A small server: the board reflects the moves that were made. */
function boardServer(initial: Card[], extra: Record<string, FakeHandler> = {}) {
  let cards = initial;
  const setStatus = (id: number, status: string): void => {
    cards = cards.map((card) => (card.id === id ? { ...card, status } : card));
  };
  const calls = serveApi({
    "GET /api/v1/jobs/board": () => makeBoard(cards),
    "GET /api/v1/profile/onboarding": () => makeOnboarding(),
    "GET /api/v1/jobs/samples": () => [],
    "GET /api/v1/gmail/status": () => makeStatus(),
    [`POST ${MOVE}`]: ({ body, params }) => {
      const id = Number(params?.path?.job_id);
      const to = (body as { status: string }).status;
      const from = cards.find((card) => card.id === id)?.status ?? "saved";
      setStatus(id, to);
      return makeTransition({ job_id: id, from_status: from, to_status: to });
    },
    [`POST ${UNDO}`]: ({ params }) => {
      const id = Number(params?.path?.job_id);
      const from = cards.find((card) => card.id === id)?.status ?? "applied";
      setStatus(id, "saved");
      return makeTransition({
        job_id: id,
        from_status: from,
        to_status: "saved",
        reason: "Move undone.",
        event_id: Number(params?.path?.event_id),
      });
    },
    ...extra,
  });
  return calls;
}

const CARDS = [
  makeCard({
    id: 1,
    title: "Data Analyst",
    company: "Lumen Health",
    next_action: "Call the recruiter",
  }),
  makeCard({
    id: 2,
    title: "BI Developer",
    company: "Nordwind",
    status: "applied",
    fit_score: 84,
    fit_band: "strong",
    stage: "fit_review",
    waiting_for_you: true,
    listing_id: 4,
    status_source: "gmail",
    next_action: "Send references",
    next_action_date: "2099-01-05",
    location: "Berlin",
    work_mode: "hybrid",
    applied_at: "2026-12-03T12:00:00Z",
  }),
];

async function moveTo(title: string, stage: string): Promise<void> {
  await userEvent.click(await screen.findByRole("button", { name: `Move or open ${title}` }));
  await userEvent.click(await screen.findByRole("menuitem", { name: stage }));
}

beforeEach(() => {
  router.push.mockClear();
  router.replace.mockClear();
  search = new URLSearchParams();
  window.localStorage.clear();
  setWide(true);
});

describe("BoardView", () => {
  it("shows one column per stage with its cards and what each card says", async () => {
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    const saved = await screen.findByTestId("column-saved");
    expect(within(saved).getByRole("heading", { level: 2, name: "Saved" })).toBeInTheDocument();
    expect(within(saved).getByRole("link", { name: "Data Analyst" })).toHaveAttribute(
      "href",
      "/board/1",
    );
    for (const stage of ["applied", "interview", "offer", "rejected"]) {
      expect(screen.getByTestId(`column-${stage}`)).toBeInTheDocument();
    }

    const applied = screen.getByTestId("column-applied");
    expect(within(applied).getByText("Nordwind")).toBeInTheDocument();
    expect(within(applied).getByText("Berlin · Hybrid")).toBeInTheDocument();
    expect(within(applied).getByText("Fit 84 · strong")).toBeInTheDocument();
    expect(within(applied).getByText("Needs your review")).toBeInTheDocument();
    expect(within(applied).getByText(/Send references · due/)).toHaveTextContent(
      "Next: Send references · due Jan 5, 2099",
    );
    expect(within(applied).getByTestId("card-date")).toHaveTextContent(/^Applied Dec 3/);
    expect(within(applied).getByRole("img", { name: "Moved by Gmail tracking" })).toBeVisible();
    // The Saved card: no place known, so no location line; the day it was saved.
    expect(within(saved).getByText("Next: Call the recruiter")).toBeVisible();
    expect(within(saved).queryByText(/·/)).not.toBeInTheDocument();
    expect(within(saved).getByTestId("card-date")).toHaveTextContent(/^Saved Dec 1/);
    expect(
      within(screen.getByTestId("column-offer")).getByText("Offers show up here."),
    ).toBeInTheDocument();
    // Every column but the folded Closed one offers "+ Add" for its own stage.
    for (const name of ["Saved", "Applied", "Interview", "Offer"]) {
      expect(screen.getByRole("button", { name: `Add an application to ${name}` })).toBeVisible();
    }
  });

  it("shows an interview's planned date and time, the Gmail mark and an offer chip", async () => {
    boardServer([
      makeCard({
        id: 5,
        title: "Mobile Engineer",
        status: "interview",
        status_source: "gmail",
        next_action: "Technical interview",
        next_action_date: "2099-03-04",
        next_action_at: "2099-03-04T13:30:00Z",
      }),
      makeCard({ id: 6, title: "Android Lead", status: "offer" }),
    ]);
    renderSignedIn(<BoardView />);

    const interview = await screen.findByTestId("column-interview");
    const due = within(interview).getByTestId("card-due");
    const at = new Date("2099-03-04T13:30:00Z");
    const time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    expect(due).toHaveTextContent(`Technical interview, Mar 4, 2099 · ${time}`);
    expect(within(due).getByRole("img", { name: "Moved by Gmail tracking" })).toBeVisible();
    expect(within(interview).queryByTestId("card-date")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("column-offer")).getByText("Offer received")).toBeVisible();
  });

  it("folds the Closed column and remembers when the user opens it", async () => {
    boardServer([makeCard({ id: 7, title: "QA Engineer", status: "rejected" })]);
    const view = renderSignedIn(<BoardView />);

    const strip = await screen.findByRole("button", { name: /Closed, 1 job \(rejected\)/ });
    expect(strip).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "QA Engineer" })).not.toBeInTheDocument();

    await userEvent.click(strip);
    const closed = screen.getByTestId("column-rejected");
    expect(within(closed).getByRole("heading", { level: 2, name: "Closed" })).toBeVisible();
    expect(within(closed).getByRole("link", { name: "QA Engineer" })).toBeVisible();
    view.unmount();

    // Still open after a refresh (this browser, this user).
    renderSignedIn(<BoardView />);
    expect(await screen.findByRole("link", { name: "QA Engineer" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Hide the Closed column" }));
    expect(screen.queryByRole("link", { name: "QA Engineer" })).not.toBeInTheDocument();
  });

  it("adds an application in the column's stage and asks for the date the user applied", async () => {
    const calls = boardServer(CARDS, {
      "POST /api/v1/jobs": () => makeCard({ id: 30, status: "applied" }),
    });
    renderSignedIn(<BoardView />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Add an application to Applied" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Add application" });
    expect(within(dialog).getByRole("combobox", { name: /Stage/ })).toHaveValue("applied");
    await userEvent.click(within(dialog).getByRole("textbox", { name: /Job posting text/ }));
    await userEvent.paste("Senior Data Analyst at Lumen Health. ".repeat(10));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add application" }));

    // No date: nothing is sent, the field says why.
    expect(await within(dialog).findByText("Enter the date you applied.")).toBeVisible();
    expect(callsTo(calls, "POST", "/api/v1/jobs")).toHaveLength(0);

    const date = within(dialog).getByLabelText(/Date you applied/);
    await userEvent.type(date, "2026-12-09");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add application" }));
    await waitFor(() => expect(callsTo(calls, "POST", "/api/v1/jobs")).toHaveLength(1));
    expect(callsTo(calls, "POST", "/api/v1/jobs")[0]?.body).toMatchObject({
      stage: "applied",
      applied_at: "2026-12-09",
    });
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/board/30"));
  });

  it("shows the List view as a sortable table and keeps the choice in the address", async () => {
    boardServer([
      ...CARDS,
      makeCard({
        id: 3,
        title: "Analytics Lead",
        company: "Aster",
        status: "interview",
        created_at: "2026-11-20T10:00:00Z",
      }),
    ]);
    const view = renderSignedIn(<BoardView />);

    await userEvent.click(await screen.findByRole("tab", { name: "List" }));
    expect(router.replace).toHaveBeenCalledWith("/board?view=list", { scroll: false });
    view.unmount();

    search = new URLSearchParams("view=list");
    renderSignedIn(<BoardView />);
    expect(await screen.findByRole("tab", { name: "List" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const table = screen.getByRole("table", { name: /Applications, sorted by Last change/ });
    const roles = () =>
      within(table)
        .getAllByTestId("board-row")
        .map((row) => within(row).getByRole("link").textContent);
    expect(roles()).toEqual(["BI Developer", "Data Analyst", "Analytics Lead"]);

    const company = within(table).getByRole("button", { name: "Company" });
    await userEvent.click(company);
    expect(company.closest("th")).toHaveAttribute("aria-sort", "ascending");
    expect(roles()).toEqual(["Analytics Lead", "Data Analyst", "BI Developer"]);
    await userEvent.click(company);
    expect(company.closest("th")).toHaveAttribute("aria-sort", "descending");
    expect(roles()).toEqual(["BI Developer", "Data Analyst", "Analytics Lead"]);

    // A click on a row opens the job; its role is also a link for the keyboard.
    await userEvent.click(within(table).getByText("Aster"));
    expect(router.push).toHaveBeenCalledWith("/board/3");
  });

  it("sorts the columns from the Sort menu", async () => {
    boardServer([
      makeCard({ id: 1, title: "First", company: "Zephyr", created_at: "2026-12-05T10:00:00Z" }),
      makeCard({
        id: 2,
        title: "Second",
        company: "Alpenglow",
        created_at: "2026-12-01T10:00:00Z",
      }),
    ]);
    renderSignedIn(<BoardView />);
    const saved = await screen.findByTestId("column-saved");
    const order = () =>
      within(saved)
        .getAllByRole("heading", { level: 3 })
        .map((h) => h.textContent);
    expect(order()).toEqual(["First", "Second"]);

    await userEvent.click(screen.getByRole("button", { name: /^Sort/ }));
    const choice = await screen.findByRole("radio", { name: "Company (A to Z)" });
    expect(screen.getByRole("radio", { name: "Stage date (newest first)" })).toBeChecked();
    await userEvent.click(choice);
    expect(order()).toEqual(["Second", "First"]);
    // The panel closes after a choice and focus returns to the chip.
    await waitFor(() => expect(screen.queryByRole("radio")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Sort: Company (A to Z)" })).toBeVisible();
  });

  it("shows when Gmail last synced, only while Gmail is connected", async () => {
    boardServer(CARDS, {
      "GET /api/v1/gmail/status": () =>
        makeStatus({
          state: "connected",
          connected: true,
          last_success_at: new Date(Date.now() - 2 * 60_000).toISOString(),
        }),
    });
    renderSignedIn(<BoardView />);
    const chip = await screen.findByTestId("gmail-sync-chip");
    expect(chip).toHaveTextContent("Synced 2 min ago");
    expect(chip).toHaveAttribute("href", "/gmail");
  });

  it("shows one stage only for ?stage=interview, with a way back to all stages", async () => {
    search = new URLSearchParams("stage=interview");
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    expect(await screen.findByTestId("column-interview")).toBeInTheDocument();
    expect(screen.queryByTestId("column-saved")).not.toBeInTheDocument();
    expect(screen.queryByTestId("column-applied")).not.toBeInTheDocument();
    expect(screen.getByTestId("stage-only")).toHaveTextContent("Showing the Interview stage only.");
    expect(screen.getByRole("link", { name: "Show all stages" })).toHaveAttribute("href", "/board");
  });

  it("ignores an unknown ?stage= value", async () => {
    search = new URLSearchParams("stage=hired");
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    expect(await screen.findByTestId("column-saved")).toBeInTheDocument();
    expect(screen.getByTestId("column-offer")).toBeInTheDocument();
    expect(screen.queryByTestId("stage-only")).not.toBeInTheDocument();
  });

  it("moves a card through its menu, offers Undo with focus on it, and undoes the move", async () => {
    const calls = boardServer(CARDS);
    renderSignedIn(<BoardView />);

    await moveTo("Data Analyst", "Applied");

    const notice = await screen.findByTestId("move-notice");
    expect(notice).toHaveTextContent("Moved “Data Analyst” from Saved to Applied.");
    expect(callsTo(calls, "POST", MOVE)[0]).toMatchObject({
      body: { status: "applied" },
      params: { path: { job_id: 1 } },
    });
    await waitFor(() =>
      expect(
        within(screen.getByTestId("column-applied")).getByRole("link", { name: "Data Analyst" }),
      ).toBeInTheDocument(),
    );

    const undo = screen.getByRole("button", { name: "Undo moving Data Analyst to Applied" });
    await waitFor(() => expect(undo).toHaveFocus());
    await userEvent.click(undo);

    await waitFor(() =>
      expect(screen.getByTestId("move-notice")).toHaveTextContent(
        "Move undone. “Data Analyst” is back in Saved.",
      ),
    );
    expect(callsTo(calls, "POST", UNDO)[0]?.params).toEqual({
      path: { job_id: 1, event_id: 11 },
    });
    await waitFor(() =>
      expect(
        within(screen.getByTestId("column-saved")).getByRole("link", { name: "Data Analyst" }),
      ).toBeInTheDocument(),
    );
    expect(screen.queryByRole("button", { name: /^Undo moving/ })).not.toBeInTheDocument();
  });

  it("says plainly why a move was refused (409) and re-reads the board", async () => {
    const calls = boardServer(CARDS, {
      [`POST ${MOVE}`]: () => {
        throw apiError(409, {
          code: "conflict",
          message: "This changed in the meantime. Please reload and try again.",
        });
      },
    });
    renderSignedIn(<BoardView />);
    await moveTo("Data Analyst", "Interview");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("“Data Analyst” was not moved");
    expect(alert).toHaveTextContent("This changed in the meantime. Please reload and try again.");
    expect(alert).toHaveAttribute("data-error-code", "conflict");
    expect(screen.queryByTestId("move-notice")).not.toBeInTheDocument();
    // The card stays where it was, and the board was asked again.
    expect(
      within(screen.getByTestId("column-saved")).getByRole("link", { name: "Data Analyst" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(callsTo(calls, "GET", "/api/v1/jobs/board").length).toBeGreaterThanOrEqual(2),
    );
  });

  it("shows the server's reason when a move is not applied, without Undo", async () => {
    boardServer(CARDS, {
      [`POST ${MOVE}`]: () =>
        makeTransition({
          applied: false,
          to_status: "saved",
          reason: "The card is already in this stage.",
          event_id: null,
        }),
    });
    renderSignedIn(<BoardView />);
    await moveTo("Data Analyst", "Applied");

    expect(await screen.findByTestId("move-notice")).toHaveTextContent(
      "“Data Analyst” was not moved. The card is already in this stage.",
    );
    expect(screen.queryByRole("button", { name: /^Undo moving/ })).not.toBeInTheDocument();
  });

  it("shows why an undo was refused (only the latest move can be undone)", async () => {
    boardServer(CARDS, {
      [`POST ${UNDO}`]: () => {
        throw apiError(422, {
          code: "invalid_input",
          message: "Only the card's most recent move can be undone.",
        });
      },
    });
    renderSignedIn(<BoardView />);
    await moveTo("Data Analyst", "Applied");
    await userEvent.click(
      await screen.findByRole("button", { name: "Undo moving Data Analyst to Applied" }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The move was not undone");
    expect(alert).toHaveTextContent("Only the card's most recent move can be undone.");
  });

  it("on a narrow screen shows one stage at a time with a stage picker", async () => {
    setWide(false);
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    const list = await screen.findByTestId("board-list");
    expect(screen.queryByTestId("board-columns")).not.toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "Data Analyst" })).toBeInTheDocument();
    expect(within(list).queryByRole("link", { name: "BI Developer" })).not.toBeInTheDocument();

    const picker = within(list).getByRole("radiogroup", { name: "Stage" });
    expect(within(picker).getByRole("radio", { name: "Saved (1)" })).toBeChecked();
    await userEvent.click(within(picker).getByRole("radio", { name: "Applied (1)" }));

    expect(within(list).getByRole("heading", { level: 2, name: "Applied" })).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "BI Developer" })).toBeInTheDocument();
    expect(within(list).queryByRole("link", { name: "Data Analyst" })).not.toBeInTheDocument();
  });

  it("searches the cards and offers to clear a search without matches", async () => {
    boardServer(CARDS);
    renderSignedIn(<BoardView />);
    await userEvent.click(await screen.findByRole("button", { name: /^Filter/ }));
    const search = await screen.findByRole("searchbox", { name: "Search applications" });

    await userEvent.type(search, "nordwind");
    expect(screen.getByTestId("board-count")).toHaveTextContent("1 of 2 jobs");
    expect(screen.queryByRole("link", { name: "Data Analyst" })).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("column-saved")).getByText("None of the 1 job here matches."),
    ).toBeInTheDocument();

    await userEvent.type(search, " zzz");
    expect(screen.getByRole("heading", { name: "No job matches" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear search and filter" }));
    expect(screen.getByRole("link", { name: "Data Analyst" })).toBeInTheDocument();
    expect(screen.getByTestId("board-count")).toHaveTextContent("2 jobs");
  });

  it("sends a user without profile and documents to the first-run steps", async () => {
    boardServer([], {
      "GET /api/v1/profile/onboarding": () =>
        makeOnboarding({
          has_profile: false,
          has_documents: false,
          is_ready: false,
          document_count: 0,
          next_step: "profile",
        }),
    });
    renderSignedIn(<BoardView />);

    const callout = await screen.findByTestId("setup-callout");
    expect(within(callout).getByRole("link", { name: "Get started" })).toHaveAttribute(
      "href",
      "/welcome?step=profile",
    );
    expect(within(callout).getByText(/Your profile:/)).toHaveTextContent("to do");
    // The board itself stays: its heading, the empty state with its two ways in.
    expect(screen.getByRole("heading", { level: 1, name: "Applications" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No applications yet" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add your first job" })).toBeEnabled();
    expect(screen.getByRole("link", { name: "Find jobs" })).toHaveAttribute("href", "/jobs");
    // No Board/List tabs or filters before there is anything to show.
    expect(screen.queryByRole("tab", { name: "List" })).not.toBeInTheDocument();
  });

  it("continues setup at the missing step and shows no callout once ready", async () => {
    boardServer(CARDS, {
      "GET /api/v1/profile/onboarding": () =>
        makeOnboarding({ has_documents: false, is_ready: false, next_step: "documents" }),
    });
    const view = renderSignedIn(<BoardView />);
    expect(await screen.findByRole("link", { name: "Continue setup" })).toHaveAttribute(
      "href",
      "/welcome?step=documents",
    );
    view.unmount();

    boardServer(CARDS);
    renderSignedIn(<BoardView />);
    await screen.findByTestId("column-saved");
    expect(screen.queryByTestId("setup-callout")).not.toBeInTheDocument();
  });

  it("shows an error with Retry when the board can't be loaded", async () => {
    boardServer(CARDS, {
      "GET /api/v1/jobs/board": () => {
        throw apiError(503, { code: "api_unreachable", message: "The server can't be reached." });
      },
    });
    renderSignedIn(<BoardView />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load your board");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("BoardView opened from the search palette", () => {
  it("?q= starts the text filter with the company and leaves the address", async () => {
    search = new URLSearchParams("q=Nordwind");
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    expect(await screen.findByRole("link", { name: "BI Developer" })).toBeVisible();
    const filter = screen.getByRole("button", { name: /, 1 active$/ });
    await userEvent.click(filter);
    expect(await screen.findByRole("searchbox", { name: "Search applications" })).toHaveValue(
      "Nordwind",
    );
    expect(screen.queryByRole("link", { name: "Data Analyst" })).not.toBeInTheDocument();
    expect(router.replace).toHaveBeenCalledWith("/board", { scroll: false });
  });

  it("?add=1 opens the Add job dialog once", async () => {
    search = new URLSearchParams("add=1");
    boardServer(CARDS);
    renderSignedIn(<BoardView />);

    expect(await screen.findByRole("dialog", { name: "Add application" })).toBeVisible();
    expect(router.replace).toHaveBeenCalledWith("/board", { scroll: false });
  });
});
