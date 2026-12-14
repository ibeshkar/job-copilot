import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/features/gmail/test-utils";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import type { SearchResponse } from "./api";
import { closeSearch, GlobalSearch, SEARCH_LABEL, SearchButton } from "./GlobalSearch";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

const SEARCH = "/api/v1/search";

const RESULTS: SearchResponse = {
  query: "data",
  groups: [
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
      type: "cv_document",
      label: "CV files",
      results: [
        {
          type: "cv_document",
          id: "7",
          label: "data-cv-2026.pdf",
          secondary: "CV Studio · 1 Dec 2026",
          href: "/cv/7",
        },
      ],
    },
  ],
};

function setUp(response: (q: string) => SearchResponse = () => RESULTS) {
  const api = mockApi({
    GET: {
      [SEARCH]: (init: { params?: { query?: { q?: string } } }) =>
        response(init.params?.query?.q ?? ""),
    },
  });
  const user = userEvent.setup();
  renderWithProviders(
    <>
      <SearchButton />
      <GlobalSearch />
    </>,
  );
  return { api, user };
}

beforeEach(() => fakeNavigation.reset("/overview"));
afterEach(() => act(() => closeSearch()));

function field() {
  return screen.getByRole("combobox", { name: SEARCH_LABEL });
}

describe("<GlobalSearch>", () => {
  it("opens from the header button with the quick actions and closes with Escape", async () => {
    const { user, api } = setUp();
    const button = screen.getByRole("button", { name: /^Open search/ });
    expect(button).toHaveAttribute("aria-keyshortcuts", "Meta+K Control+K");

    await user.click(button);

    const dialog = await screen.findByRole("dialog", { name: "Search" });
    expect(field()).toHaveFocus();
    const list = within(dialog).getByRole("listbox", { name: "Search results and actions" });
    const actions = within(list).getByRole("group", { name: "Actions" });
    expect(
      within(actions)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([
      "Add jobPut a role on Applications",
      "Upload CVCheck a CV in CV Studio",
      "Sync GmailLook for new application emails",
      "New chatAsk Copilot Chat",
      "Find jobsSearch job sources",
    ]);
    expect(api.to("GET", SEARCH)).toHaveLength(0); // nothing typed: no request

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Search" })).toBeNull());
  });

  it("opens with Ctrl+K", async () => {
    const { user } = setUp();
    await user.keyboard("{Control>}k{/Control}");
    expect(await screen.findByRole("dialog", { name: "Search" })).toBeInTheDocument();
  });

  it("searches as you type, grouped, and the keyboard opens a result", async () => {
    const { user, api } = setUp();
    await user.click(screen.getByRole("button", { name: /^Open search/ }));
    await user.type(field(), "data");

    const list = screen.getByRole("listbox", { name: "Search results and actions" });
    const jobs = await within(list).findByRole("group", { name: "Applications" });
    expect(within(jobs).getByRole("option", { name: /Data Engineer/ })).toBeVisible();
    expect(within(list).getByRole("group", { name: "CV files" })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("2 results");
    // One request for the settled query, not one per key.
    expect(api.to("GET", SEARCH).map((c) => c.init.params?.query?.q)).toEqual(["data"]);

    // The first result is the active option; ↓ moves to the next and Enter opens it.
    const options = within(list).getAllByRole("option");
    await waitFor(() => expect(options[0]).toHaveAttribute("aria-selected", "true"));
    expect(field()).toHaveAttribute("aria-activedescendant", options[0]!.id);
    await user.keyboard("{ArrowDown}");
    await waitFor(() => expect(field()).toHaveAttribute("aria-activedescendant", options[1]!.id));
    await user.keyboard("{Enter}");
    expect(fakeNavigation.router.push).toHaveBeenCalledWith("/cv/7");
  });

  it("says when nothing matches and still offers matching actions", async () => {
    const { user } = setUp((q) => ({ query: q, groups: [] }));
    await user.click(screen.getByRole("button", { name: /^Open search/ }));
    await user.type(field(), "mail");

    expect(await screen.findByTestId("global-search-empty")).toHaveTextContent(
      "No applications, jobs, companies, chats or CV files match “mail”.",
    );
    expect(screen.getByRole("status")).toHaveTextContent("No matches in your data");
    const actions = screen.getByRole("group", { name: "Actions" });
    await user.click(within(actions).getByRole("option", { name: /Sync Gmail/ }));
    expect(fakeNavigation.router.push).toHaveBeenCalledWith("/gmail?sync=1");
  });

  it("asks for two characters before searching", async () => {
    const { user, api } = setUp();
    await user.click(screen.getByRole("button", { name: /^Open search/ }));
    await user.type(field(), "d");
    expect(screen.getByText("Type at least 2 characters to search your data.")).toBeVisible();
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(api.to("GET", SEARCH)).toHaveLength(0);
  });
});
