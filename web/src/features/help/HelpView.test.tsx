import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderSignedIn } from "@/features/board/testing";
import { mockApi } from "@/features/gmail/test-utils";
import { fakeNavigation } from "@/test/navigation";

import { HelpView } from "./HelpView";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

const INFO = { available: true, history_turns: 3, max_chars: 2000, sections: ["Adding jobs"] };

function setUp() {
  const api = mockApi({ GET: { "/api/v1/help": INFO } });
  renderSignedIn(<HelpView />);
  const writes = () => api.calls.filter((call) => call.method !== "GET");
  return { api, writes };
}

beforeEach(() => {
  fakeNavigation.reset("/help");
  window.localStorage.clear();
});

const status = () => screen.getByTestId("practice-status");
const player = () => screen.getByTestId("tutorial-player");

describe("<HelpView> — guided tutorials", () => {
  it("opens the first tutorial at step 1 with its practice card", async () => {
    setUp();
    const items = screen.getAllByTestId("tutorial-item");
    expect(items.map((item) => item.textContent)).toEqual([
      "Save your first job2 min",
      "Review your CV3 min",
      "Track an application2 min",
      "Connect Gmail3 min",
      "Research a company2 min",
      "Get new jobs every day2 min",
    ]);
    expect(items[0]).toHaveAttribute("aria-current", "step");
    expect(within(player()).getByRole("heading", { name: "Save your first job" })).toBeVisible();
    expect(screen.getByTestId("tutorial-step")).toHaveTextContent("Step 1 of 3");
    expect(screen.getByText("Practice changes won't affect your board.")).toBeVisible();
    expect(status()).toHaveAttribute("aria-live", "polite");
    expect(status()).toHaveTextContent("Type a role in the search box above and select Search.");
    expect(screen.getByTestId("practice-target")).toContainElement(
      screen.getByRole("textbox", { name: "Role or job title" }),
    );
    expect(screen.queryByRole("button", { name: "Back" })).not.toBeInTheDocument();
  });

  it("walks through Save your first job without a single write request", async () => {
    const user = userEvent.setup();
    const { writes } = setUp();
    await user.type(screen.getByRole("textbox", { name: "Role or job title" }), "Android");
    await user.click(within(player()).getByRole("button", { name: "Search" }));
    expect(status()).toHaveTextContent("Done: one sample role was found.");

    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByTestId("tutorial-step")).toHaveTextContent("Step 2 of 3");
    expect(screen.getAllByTestId("tutorial-item")[0]).toHaveTextContent("Step 2 of 3");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("button", { name: "Saved" })).toHaveAttribute("aria-pressed", "true");
    expect(status()).toHaveTextContent("Saved: the role is now in your Saved column.");

    await user.click(screen.getByRole("button", { name: "Next" }));
    const column = screen.getByTestId("practice-column-saved");
    // The real board card, without a link to a job page that does not exist.
    expect(within(column).queryByRole("link")).not.toBeInTheDocument();
    await user.click(within(column).getByRole("heading", { name: "Senior Android Engineer" }));
    expect(status()).toHaveTextContent("on your real board this opens the job's details");
    expect(screen.getByRole("link", { name: "Open Find jobs" })).toHaveAttribute("href", "/jobs");

    await user.click(screen.getByRole("button", { name: "Done: Save your first job" }));
    expect(status()).toHaveTextContent("Tutorial finished.");
    expect(screen.getAllByTestId("tutorial-item")[0]).toHaveTextContent("Done");
    expect(writes()).toEqual([]);
  });

  it("keeps progress in this browser and can restart", async () => {
    const user = userEvent.setup();
    setUp();
    await user.click(screen.getByRole("button", { name: "Next" }));
    const stored = Object.entries(window.localStorage).find(([key]) =>
      key.includes("help:tutorials"),
    );
    expect(JSON.parse(stored?.[1] ?? "{}")).toEqual({ "save-job": { step: 1, finished: false } });
    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByTestId("tutorial-step")).toHaveTextContent("Step 1 of 3");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(screen.getByRole("button", { name: "Restart" }));
    expect(screen.getByTestId("tutorial-step")).toHaveTextContent("Step 1 of 3");
  });

  it("practises a move on the real board card and undoes it", async () => {
    const user = userEvent.setup();
    const { writes } = setUp();
    await user.click(screen.getByRole("button", { name: /^Track an application/ }));
    await user.click(screen.getByRole("button", { name: "Move or open Senior Android Engineer" }));
    expect(screen.queryByRole("menuitem", { name: "Open job page" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("menuitem", { name: "Applied" }));
    expect(screen.getByTestId("practice-column-applied")).toBeVisible();
    expect(status()).toHaveTextContent("Moved: the card is in Applied.");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(within(player()).getByRole("button", { name: "Undo" }));
    expect(screen.getByTestId("practice-column-saved")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.type(screen.getByRole("textbox", { name: "Next action" }), "Call the recruiter");
    await user.click(screen.getByRole("button", { name: "Save next action" }));
    expect(screen.getByTestId("practice-column-saved")).toHaveTextContent("Call the recruiter");
    expect(writes()).toEqual([]);
  });

  it("the search filters tutorials and questions", async () => {
    const user = userEvent.setup();
    setUp();
    await user.type(screen.getByRole("searchbox", { name: "Search guides" }), "gmail");
    expect(screen.getAllByTestId("tutorial-item").map((item) => item.textContent)).toEqual([
      "Connect Gmail3 min",
    ]);
    // The player follows the list when the open tutorial no longer matches.
    expect(within(player()).getByRole("heading", { level: 2 })).toHaveTextContent("Connect Gmail");
    await user.clear(screen.getByRole("searchbox", { name: "Search guides" }));
    await user.type(screen.getByRole("searchbox", { name: "Search guides" }), "fit score");
    expect(screen.getByRole("button", { name: "Why is my fit score low?" })).toBeVisible();
    expect(screen.getByText("No tutorial matches your search.")).toBeVisible();
    await user.type(screen.getByRole("searchbox", { name: "Search guides" }), " zzz");
    expect(screen.getByText(/No guide or question matches/)).toBeVisible();
  });

  it("keeps the help bot and the privacy note with the Logo.dev line", async () => {
    setUp();
    expect(
      await screen.findByRole("textbox", { name: /^Your question about using/ }),
    ).toBeVisible();
    expect(screen.getByRole("heading", { name: "Your data" })).toBeVisible();
    expect(screen.getByText(/loaded by your browser from Logo\.dev/)).toBeVisible();
  });
});
