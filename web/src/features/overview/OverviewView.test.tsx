import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { makeStatus, mockApi, type Routes } from "@/features/gmail/test-utils";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import type { ActivityItem, Overview } from "./api";
import { OverviewView } from "./OverviewView";
import { at, makeAction, makeItem, makeOnboarding, makeOverview, NOW } from "./test-utils";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

beforeEach(() => {
  fakeNavigation.reset("/overview");
  vi.useFakeTimers({ toFake: ["Date"], now: NOW });
});
afterEach(() => vi.useRealTimers());

const P = {
  overview: "/api/v1/insights/overview",
  activity: "/api/v1/insights/activity",
  onboarding: "/api/v1/profile/onboarding",
  gmail: "/api/v1/gmail/status",
  undo: "/api/v1/jobs/{job_id}/history/{event_id}/undo",
};

function setUp(overview: Overview, feed: ActivityItem[], { documents = true, gmail = true } = {}) {
  const routes: Routes = {
    GET: {
      [P.overview]: overview,
      [P.activity]: feed,
      [P.onboarding]: makeOnboarding({ has_documents: documents }),
      [P.gmail]: makeStatus({ connected: gmail }),
    },
    POST: { [P.undo]: { ok: true } },
  };
  const api = mockApi(routes);
  renderWithProviders(<OverviewView />);
  return { api, routes };
}

const FEED = [
  makeAction(7, "Interview", at(1, 10), "interview"),
  makeItem({
    id: "review-2",
    kind: "gmail_review",
    title: "Your application",
    evidence_id: 9,
    review_id: 2,
    company: "Falkenberg Systems",
    job: null,
  }),
  makeItem({ id: "move-5", event_id: 5, from_status: "applied", to_status: "interview" }),
  makeItem({ id: "move-4", event_id: 4, can_undo: false, source: "gmail" }),
  makeAction(8, "Send the portfolio", at(-1), "applied", false),
];

describe("<OverviewView>", () => {
  it("shows a tile per stage that opens the board filtered to it", async () => {
    setUp(makeOverview(), FEED);
    const tiles = await screen.findAllByTestId("overview-stage");
    expect(tiles.map((tile) => tile.getAttribute("href"))).toEqual([
      "/board?stage=saved",
      "/board?stage=applied",
      "/board?stage=interview",
      "/board?stage=offer",
      "/board?stage=rejected",
    ]);
    expect(tiles[1]).toHaveTextContent("Applied 3");
    expect(tiles[4]).toHaveTextContent("Closed 1");
  });

  it("has a New jobs today tile that opens the search with the most new jobs, filtered", async () => {
    setUp(makeOverview({ new_jobs_today: 12, new_jobs_search_id: 4 }), FEED);
    const tile = await screen.findByTestId("overview-new-jobs");
    expect(tile).toHaveTextContent("New jobs today 12");
    expect(tile).toHaveAttribute("href", "/jobs?search=4&new=1");
  });

  it("the New jobs today tile opens Find jobs when no daily search found anything", async () => {
    setUp(makeOverview(), FEED);
    const tile = await screen.findByTestId("overview-new-jobs");
    expect(tile).toHaveTextContent("New jobs today 0");
    expect(tile).toHaveAttribute("href", "/jobs");
  });

  it("sorts the feed into its sections", async () => {
    setUp(makeOverview(), FEED);
    const attention = await screen.findByTestId("overview-attention");
    expect(within(attention).getByRole("link")).toHaveAttribute(
      "href",
      "/gmail?tab=review&update=message-9",
    );
    expect(attention).toHaveTextContent("Falkenberg Systems: an email needs your decision");
    const interviews = screen.getByTestId("overview-interviews");
    expect(interviews).toHaveTextContent("Android Engineer · Nordlicht Robotics");
    expect(interviews).toHaveTextContent("Tomorrow, 10:00");
    const actions = screen.getByTestId("overview-next-actions");
    expect(actions).toHaveTextContent("Send the portfolio");
    expect(actions).toHaveTextContent("Overdue · Yesterday");
    expect(screen.getAllByTestId("overview-change")).toHaveLength(2);
    expect(screen.queryByTestId("overview-first-steps")).not.toBeInTheDocument();
  });

  it("puts what to do before what happened in one column (phones, narrow windows)", async () => {
    // jsdom's matchMedia matches nothing, so this is the layout below 1200 px.
    setUp(makeOverview(), FEED);
    await screen.findByTestId("overview-attention");
    const order = screen
      .getAllByRole("heading", { level: 2 })
      .map((heading) => heading.textContent?.replace(/\d+$/, ""));
    expect(order).toEqual([
      "Needs your attention",
      "Upcoming interviews",
      "Next actions",
      "Recent changes",
    ]);
  });

  it("keeps two columns on a wide screen", async () => {
    const matchMedia = window.matchMedia;
    window.matchMedia = ((query: string) => ({
      ...matchMedia(query),
      matches: query.includes("min-width: 75em"),
    })) as typeof window.matchMedia;
    try {
      setUp(makeOverview(), FEED);
      const attention = await screen.findByTestId("overview-attention");
      const columns = attention.parentElement!.parentElement!.children;
      expect(columns).toHaveLength(2);
      expect(
        within(columns[0] as HTMLElement)
          .getAllByRole("heading", { level: 2 })
          .map((heading) => heading.textContent?.replace(/\d+$/, "")),
      ).toEqual(["Needs your attention", "Recent changes"]);
    } finally {
      window.matchMedia = matchMedia;
    }
  });

  it("offers Undo only on a card's latest move, and undoes it", async () => {
    const user = userEvent.setup();
    const { api } = setUp(makeOverview(), FEED);
    const [latest, older] = await screen.findAllByTestId("overview-change");
    expect(within(older!).queryByRole("button")).not.toBeInTheDocument();
    expect(older).toHaveTextContent("From an email");
    await user.click(
      within(latest!).getByRole("button", { name: "Undo: Android Engineer back to Applied" }),
    );
    expect(api.to("POST", P.undo)[0]?.init).toMatchObject({
      params: { path: { job_id: 3, event_id: 5 } },
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Undone: Android Engineer is back at Applied.",
    );
  });

  it("shows the three first steps on a new account instead of empty panels", async () => {
    setUp(
      makeOverview({
        total: 0,
        stages: makeOverview().stages.map((stage) => ({ ...stage, count: 0 })),
      }),
      [],
      { documents: false, gmail: false },
    );
    const steps = await screen.findByTestId("overview-first-steps");
    expect(
      within(steps).getByRole("heading", { name: "Get started in three steps" }),
    ).toBeVisible();
    expect(steps).toHaveTextContent("0 of 3 done");
    expect(within(steps).getByRole("link", { name: "Add documents" })).toHaveAttribute(
      "href",
      "/memory#documents",
    );
    expect(within(steps).getByRole("link", { name: "Find jobs" })).toHaveAttribute("href", "/jobs");
    expect(within(steps).getByRole("link", { name: "Connect Gmail" })).toHaveAttribute(
      "href",
      "/gmail",
    );
    expect(screen.queryByTestId("overview-stage")).not.toBeInTheDocument();
    expect(screen.queryByTestId("overview-attention")).not.toBeInTheDocument();
  });

  it("a new account sees the New jobs today tile alone once a daily search found jobs", async () => {
    setUp(
      makeOverview({
        total: 0,
        stages: makeOverview().stages.map((stage) => ({ ...stage, count: 0 })),
        new_jobs_today: 3,
        new_jobs_search_id: 9,
      }),
      [],
      { documents: false, gmail: false },
    );
    const tile = await screen.findByTestId("overview-new-jobs");
    expect(tile).toHaveAttribute("href", "/jobs?search=9&new=1");
    expect(screen.queryByTestId("overview-stage")).not.toBeInTheDocument();
  });

  it("a new account without new jobs shows no tile at all", async () => {
    setUp(
      makeOverview({
        total: 0,
        stages: makeOverview().stages.map((stage) => ({ ...stage, count: 0 })),
      }),
      [],
      { documents: false, gmail: false },
    );
    await screen.findByTestId("overview-first-steps");
    expect(screen.queryByTestId("overview-new-jobs")).not.toBeInTheDocument();
  });

  it("keeps a short reminder while setup is unfinished, and hides it when done", async () => {
    setUp(makeOverview(), FEED, { gmail: false });
    const steps = await screen.findByTestId("overview-first-steps");
    expect(steps).toHaveTextContent("Finish setting up");
    expect(steps).toHaveTextContent("2 of 3 done");
  });
});
