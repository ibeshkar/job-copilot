import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/features/gmail/test-utils";
import { api as apiClient } from "@/lib/api";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import { at, NOW } from "../overview/test-utils";
import type { NotificationFeed } from "./api";
import { NotificationBell } from "./NotificationBell";
import { makeFeed, makeNotification } from "./test-utils";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

const FEED_PATH = "/api/v1/notifications";
const SEEN_PATH = "/api/v1/notifications/seen";

beforeEach(() => {
  fakeNavigation.reset("/overview");
  vi.useFakeTimers({ toFake: ["Date"], now: NOW });
});
afterEach(() => vi.useRealTimers());

const NEWEST = at(0, 9);
const FEED = makeFeed([
  makeNotification({
    id: "review-2",
    kind: "gmail_review",
    at: NEWEST,
    job: null,
    company: "Falkenberg Systems",
    title: "Your application",
    evidence_id: 9,
  }),
  makeNotification({ id: "move-1", at: at(0, 8) }),
  makeNotification({
    id: "run-x",
    kind: "run_failed",
    at: at(-1, 8),
    unread: false,
    job: null,
    title: "Gmail sync",
    run_kind: "gmail_sync",
  }),
]);

function setUp(feed: NotificationFeed = FEED) {
  const api = mockApi({
    GET: { [FEED_PATH]: feed },
    POST: { [SEEN_PATH]: { seen_at: NEWEST, unread_count: 0 } },
  });
  const user = userEvent.setup();
  renderWithProviders(<NotificationBell />);
  return { api, user };
}

describe("<NotificationBell>", () => {
  it("shows the unread count in its name and lists the newest items", async () => {
    const { api, user } = setUp();
    const bell = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    expect(bell).toHaveAttribute("aria-expanded", "false");

    await user.click(bell);

    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    const items = within(panel)
      .getAllByRole("link")
      .filter((l) => l.textContent !== "View all");
    expect(items.map((link) => link.getAttribute("href"))).toEqual([
      "/gmail?tab=review&update=message-9",
      "/board/3",
      "/gmail",
    ]);
    expect(items[0]).toHaveTextContent("Unread: Falkenberg Systems: an email needs your decision");
    expect(items[1]).toHaveTextContent("Nordlicht Robotics: moved to Interview");
    expect(items[2]).toHaveTextContent("Gmail sync did not finish");
    expect(items[2]).not.toHaveTextContent("Unread");
    expect(within(panel).getByRole("link", { name: "View all" })).toHaveAttribute(
      "href",
      "/overview#recent",
    );

    // Opening marks everything up to the newest item as seen; the dots stay while it's open.
    await waitFor(() => expect(api.to("POST", SEEN_PATH)).toHaveLength(1));
    expect(api.to("POST", SEEN_PATH)[0]!.init.body).toEqual({ until: NEWEST });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument(),
    );
    expect(items[0]).toHaveTextContent("Unread");
  });

  it("marks the list seen when it arrives after the bell was opened", async () => {
    const api = mockApi({
      GET: { [FEED_PATH]: FEED },
      POST: { [SEEN_PATH]: { seen_at: NEWEST, unread_count: 0 } },
    });
    // Hold the first answer back, as on a slow server, and open the bell before it arrives.
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const answer = vi.mocked(apiClient.GET).getMockImplementation()!;
    vi.mocked(apiClient.GET).mockImplementation((async (...args: Parameters<typeof answer>) => {
      await gate;
      return answer(...args);
    }) as never);
    const user = userEvent.setup();
    renderWithProviders(<NotificationBell />);

    await user.click(screen.getByRole("button", { name: "Notifications" }));
    await screen.findByRole("dialog", { name: "Notifications" });
    expect(api.to("POST", SEEN_PATH)).toHaveLength(0);

    release();
    await waitFor(() => expect(api.to("POST", SEEN_PATH)).toHaveLength(1));
    expect(api.to("POST", SEEN_PATH)[0]!.init.body).toEqual({ until: NEWEST });
  });

  it("is keyboard operable: Enter opens, focus moves in, Escape closes and returns focus", async () => {
    const { user } = setUp();
    const bell = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    bell.focus();
    await user.keyboard("{Enter}");
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    await waitFor(() => expect(panel.contains(document.activeElement)).toBe(true));
    expect(screen.getByRole("button", { name: /^Notifications/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Notifications" })).toBeNull());
    expect(screen.getByRole("button", { name: /^Notifications/ })).toHaveFocus();
  });

  it("says when there is nothing and doesn't mark anything seen", async () => {
    const { api, user } = setUp(makeFeed([]));
    await user.click(await screen.findByRole("button", { name: "Notifications" }));
    expect(await screen.findByText(/^Nothing new\./)).toBeVisible();
    expect(api.to("POST", SEEN_PATH)).toHaveLength(0);
  });

  it("closes when an item is opened", async () => {
    const { user } = setUp();
    await user.click(await screen.findByRole("button", { name: "Notifications, 2 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    await user.click(within(panel).getByRole("link", { name: /moved to Interview/ }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Notifications" })).toBeNull());
  });
});
