import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import type { InboxTab } from "./inbox";
import { InboxView } from "./InboxView";
import {
  makeAlertUpdate,
  makeBoard,
  makeCard,
  makeEvidence,
  makeReviewUpdate,
  makeUpdate,
  makeUpdates,
  mockApi,
  P,
  type Routes,
} from "./test-utils";
import type { GmailUpdate, GmailUpdates } from "./types";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

beforeEach(() => fakeNavigation.reset("/gmail"));

const CARDS = [
  makeCard({ id: 1 }),
  makeCard({ id: 4, title: "Backend Engineer", company: "Falkenberg Systems", status: "applied" }),
  makeCard({ id: 5, title: "Platform Engineer", company: "Falkenberg Systems", status: "applied" }),
];

function setUp(page: GmailUpdates, tab: InboxTab = "all") {
  const routes: Routes = {
    GET: { [P.updates]: page, [P.board]: makeBoard(CARDS) },
    POST: {},
  };
  const api = mockApi(routes);
  const onOutcome = vi.fn();
  renderWithProviders(<InboxView tab={tab} lastResult={null} onOutcome={onOutcome} />);
  return { routes, api, onOutcome };
}

async function open(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByRole("link", { name }));
  return screen.findByTestId("inbox-event");
}

const withInterview = (state: "proposed" | "confirmed"): GmailUpdate =>
  makeUpdate({
    message: makeEvidence({
      interview: { at: "2026-12-16T09:00:00Z", timezone: "Europe/Berlin", state },
    }),
  });

describe("<InboxView> — the list", () => {
  it("lists each update with its name, type, time and status chip, newest first", async () => {
    setUp(makeUpdates([makeUpdate(), makeReviewUpdate(), makeAlertUpdate()]));
    const rows = await screen.findAllByTestId("inbox-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Nordlicht Robotics");
    expect(rows[0]).toHaveTextContent("Interview invitation");
    expect(rows[0]).toHaveTextContent("Board updated");
    expect(rows[1]).toHaveTextContent("Needs review");
    expect(rows[2]).toHaveTextContent("LinkedIn");
    expect(rows[2]).toHaveTextContent("3 listings imported");
    expect(rows[2]).toHaveTextContent("Job alert");
    expect(within(rows[0]!).getByRole("link", { name: "Nordlicht Robotics" })).toHaveAttribute(
      "href",
      "/gmail?update=message-9",
    );
  });

  it("the search filters the loaded rows on the client", async () => {
    const user = userEvent.setup();
    const { api } = setUp(makeUpdates([makeUpdate(), makeReviewUpdate(), makeAlertUpdate()]));
    await screen.findAllByTestId("inbox-row");
    await user.type(screen.getByRole("searchbox", { name: "Search messages" }), "falkenberg");
    expect(screen.getAllByTestId("inbox-row")).toHaveLength(1);
    await user.clear(screen.getByRole("searchbox", { name: "Search messages" }));
    await user.type(screen.getByRole("searchbox", { name: "Search messages" }), "nothing like it");
    expect(screen.getByTestId("inbox-no-match")).toBeVisible();
    // Searching asks the server nothing.
    expect(api.to("GET", P.updates)).toHaveLength(1);
  });

  it("says what each tab is for when it is empty, and loads older pages on request", async () => {
    const user = userEvent.setup();
    const { routes, api } = setUp(makeUpdates([makeUpdate()], { next_cursor: "abc" }));
    await screen.findByTestId("inbox-row");
    routes.GET![P.updates] = makeUpdates([makeAlertUpdate()]);
    await user.click(screen.getByRole("button", { name: "Show older updates" }));
    await waitFor(() => expect(screen.getAllByTestId("inbox-row")).toHaveLength(2));
    expect(api.to("GET", P.updates)[1]?.init.params?.query).toMatchObject({
      tab: "all",
      cursor: "abc",
    });
    expect(screen.queryByRole("button", { name: "Show older updates" })).not.toBeInTheDocument();
  });

  it("an empty review tab says nothing is waiting", async () => {
    setUp(makeUpdates([]), "review");
    expect(await screen.findByTestId("inbox-empty")).toHaveTextContent("Nothing needs your review");
  });
});

describe("<InboxView> — the open update", () => {
  it("a message: sender, time, subject, what was detected and the application it changed; no email text", async () => {
    const user = userEvent.setup();
    setUp(makeUpdates([makeUpdate()]));
    const event = await open(user, "Nordlicht Robotics");

    expect(
      within(event).getByRole("heading", {
        level: 2,
        name: "Einladung zum Vorstellungsgespräch – Machine Learning Engineer (NR-2041)",
      }),
    ).toBeVisible();
    // The company first, the sender's domain as the secondary line.
    expect(within(event).getByTestId("inbox-sender")).toHaveTextContent(/^Nordlicht Robotics$/);
    expect(event).toHaveTextContent("nordlicht-robotics.example");
    expect(within(event).getByTestId("inbox-open-in-gmail")).toHaveTextContent(
      "Sample message, not in Gmail",
    );
    // The page header carries the "Fixture data" badge; the update does not repeat it.
    expect(within(event).queryByText("Fixture data")).toBeNull();
    expect(event).toHaveTextContent("Interview invitation");
    // The rule phrases in plain grouped wording, not "subject:" chips.
    const detected = within(event).getByTestId("inbox-detected");
    expect(detected).toHaveTextContent("In the subject: “einladung zum vorstellungsgespräch”");
    expect(detected).not.toHaveTextContent(/^subject: /);
    expect(detected).not.toHaveTextContent("body:");
    const application = within(event).getByRole("region", { name: "Application updated" });
    expect(application).toHaveTextContent("Machine Learning Engineer");
    expect(within(application).getByTestId("stage-change")).toHaveAttribute("data-from", "applied");
    expect(within(application).getByTestId("stage-change")).toHaveAttribute("data-to", "interview");
    expect(within(application).getByRole("link", { name: "View application" })).toHaveAttribute(
      "href",
      "/board?job=1",
    );
    expect(
      within(application).getByRole("button", { name: /^Undo change: Machine Learning Engineer/ }),
    ).toBeVisible();
  });

  it("Open in Gmail goes to the thread in the connected account, in a new tab", async () => {
    const user = userEvent.setup();
    setUp(
      makeUpdates([makeUpdate({ data_origin: "live" })], { gmail_account: "mira@example.com" }),
    );
    const event = await open(user, "Nordlicht Robotics");
    const link = within(event).getByRole("link", { name: /Open in Gmail/ });
    expect(link).toHaveAttribute(
      "href",
      "https://mail.google.com/mail/?authuser=mira%40example.com#all/t001",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("text from the email is shown as text, never as markup", async () => {
    const user = userEvent.setup();
    const update = makeUpdate({
      message: makeEvidence({ subject: '<img src=x onerror="alert(1)">Hello' }),
    });
    setUp(makeUpdates([update]));
    const event = await open(user, "Nordlicht Robotics");
    expect(event.querySelector("img[src='x']")).toBeNull();
    expect(event).toHaveTextContent('<img src=x onerror="alert(1)">Hello');
  });

  it("a proposed interview time is confirmed into the application's next action", async () => {
    const user = userEvent.setup();
    const { routes, api, onOutcome } = setUp(makeUpdates([withInterview("proposed")]));
    routes.POST![P.interviewConfirm] = {
      update: withInterview("confirmed"),
      message: "The interview time is the application's next action now.",
    };
    const event = await open(user, "Nordlicht Robotics");
    const when = within(event).getByTestId("inbox-interview");
    expect(when).toHaveAttribute("data-state", "proposed");
    expect(when).toHaveTextContent("Dec 16 · 10:00 CET");

    await user.click(within(when).getByRole("button", { name: /^Confirm the interview time/ }));

    await waitFor(() => expect(api.to("POST", P.interviewConfirm)).toHaveLength(1));
    expect(api.to("POST", P.interviewConfirm)[0]?.init.params?.path).toEqual({ evidence_id: 9 });
    await waitFor(() =>
      expect(onOutcome).toHaveBeenCalledWith({
        tone: "green",
        text: "The interview time is the application's next action now.",
      }),
    );
  });

  it("Undo change asks first, then undoes the move", async () => {
    const user = userEvent.setup();
    const { routes, api, onOutcome } = setUp(makeUpdates([makeUpdate()]));
    routes.POST![P.undo] = {
      job_id: 1,
      event_id: 7,
      from_status: "interview",
      to_status: "applied",
      message: "Undone.",
    };
    const event = await open(user, "Nordlicht Robotics");
    await user.click(within(event).getByRole("button", { name: /^Undo change:/ }));
    const dialog = await screen.findByRole("dialog", { name: "Undo this change?" });
    expect(dialog).toHaveTextContent("goes back from Interview to Applied");
    expect(api.to("POST", P.undo)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Undo change" }));
    await waitFor(() => expect(api.to("POST", P.undo)).toHaveLength(1));
    await waitFor(() =>
      expect(onOutcome).toHaveBeenCalledWith({
        tone: "green",
        text: "The change was undone: the card is back at Applied.",
      }),
    );
  });

  it("a message under review shows its candidates and the decision, without repeating the message", async () => {
    const user = userEvent.setup();
    setUp(makeUpdates([makeReviewUpdate()]), "review");
    const event = await open(user, "Falkenberg Systems");
    const decision = within(event).getByTestId("gmail-review-item");
    expect(decision).toHaveTextContent("2 cards at this employer fit");
    expect(
      within(decision).getByRole("radio", { name: /Platform Engineer — Falkenberg Systems/ }),
    ).toBeVisible();
    expect(within(decision).getByRole("button", { name: /^Link message to card:/ })).toBeDisabled();
    // The subject is the card's title, once.
    expect(within(event).getAllByText("Ihre Bewerbung bei Falkenberg Systems")).toHaveLength(1);
    expect(within(event).queryByRole("region", { name: "Application updated" })).toBeNull();
  });

  it("a job alert says how many listings it brought and links to exactly those", async () => {
    const user = userEvent.setup();
    setUp(makeUpdates([makeAlertUpdate()]), "alerts");
    const event = await open(user, "LinkedIn");
    expect(within(event).getByRole("heading", { name: "Imported 3 listings" })).toBeVisible();
    expect(event).toHaveTextContent("2 new, 1 already known and updated");
    expect(within(event).getByRole("link", { name: "Show them in Find jobs" })).toHaveAttribute(
      "href",
      "/jobs?view=saved&alert=3",
    );
  });
});
