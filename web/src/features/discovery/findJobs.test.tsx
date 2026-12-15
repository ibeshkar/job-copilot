// Tests of the Find jobs pieces added in the redesign: the quick skills check, a result in
// the list, the saved searches menu and the labels they use.

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import { ageLabel, providerName, resultSourceLabel } from "./labels";
import { ResultCard } from "./ResultCard";
import { SavedSearchesMenu } from "./SavedSearchesMenu";
import { SkillsCheckPanel } from "./SkillsCheckPanel";
import { callsTo, serveApi, type FakeCall } from "./testApi";
import { makeListing, makeSearchPage } from "./testData";
import type { SearchSummary, SkillsCheck } from "./types";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);

beforeEach(() => fakeNavigation.reset("/jobs"));

const NOTE = "Word match against your documents. The full fit analysis checks evidence.";

function skillsCheck(overrides: Partial<SkillsCheck> = {}): SkillsCheck {
  return {
    listing_id: 1,
    method: "lexical",
    has_documents: true,
    chunks_indexed: 5,
    skills: [
      {
        skill: "Kotlin",
        source: "tag",
        status: "found",
        evidence: {
          chunk_id: "doc-7#2",
          doc_name: "Jane CV.pdf",
          document_id: 7,
          snippet: "Built the Kotlin checkout flow.",
        },
      },
      { skill: "GraphQL", source: "description", status: "not_found", evidence: null },
    ],
    note: NOTE,
    ...overrides,
  };
}

describe("SkillsCheckPanel", () => {
  it("links every found skill to the document passage and marks the missing ones", async () => {
    serveApi({ "GET /api/v1/discovery/listings/{listing_id}/skills-check": () => skillsCheck() });
    const onRunFit = vi.fn();
    const onTailor = vi.fn();
    renderWithProviders(<SkillsCheckPanel listingId={1} onRunFit={onRunFit} onTailor={onTailor} />);

    const panel = await screen.findByTestId("skills-check");
    const items = await within(panel).findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Kotlin — found in Jane CV.pdf");
    expect(items[0]).toHaveTextContent("Built the Kotlin checkout flow.");
    const source = within(items[0]!).getByRole("link", { name: "Jane CV.pdf" });
    expect(source).toHaveAttribute("href", "/memory#document-7");
    expect(source).toHaveAttribute("title", "Passage doc-7#2");
    expect(items[1]).toHaveTextContent("GraphQL — not found in your documents");
    expect(within(items[1]!).queryByRole("link")).toBeNull();
    expect(screen.getByText(NOTE)).toBeVisible();

    await userEvent.click(within(panel).getByRole("button", { name: /Run full fit analysis/ }));
    await userEvent.click(within(panel).getByRole("button", { name: /Tailor my CV/ }));
    expect(onRunFit).toHaveBeenCalledTimes(1);
    expect(onTailor).toHaveBeenCalledTimes(1);
  });

  it("says so when there are no documents to check against", async () => {
    serveApi({
      "GET /api/v1/discovery/listings/{listing_id}/skills-check": () =>
        skillsCheck({
          has_documents: false,
          chunks_indexed: 0,
          skills: [{ skill: "Kotlin", source: "tag", status: "not_found", evidence: null }],
        }),
    });
    renderWithProviders(<SkillsCheckPanel listingId={1} onRunFit={vi.fn()} onTailor={vi.fn()} />);
    const panel = await screen.findByTestId("skills-check");
    await waitFor(() => expect(panel).toHaveTextContent(/no documents/i));
    expect(within(panel).getByRole("link", { name: "Add your CV in Memory" })).toHaveAttribute(
      "href",
      "/memory#documents",
    );
  });
});

describe("ResultCard", () => {
  const now = Date.parse("2026-12-01T19:00:00Z");

  it("shows role, company, place and mode, source and age, and selects without navigating", async () => {
    const onSelect = vi.fn();
    const listing = makeListing({
      id: 9,
      provider: "linkedin",
      provider_name: "LinkedIn",
      source_kind: "imported_alert",
      posted_at: "2026-11-29T19:00:00Z",
    });
    renderWithProviders(
      <ul>
        <ResultCard
          listing={listing}
          selected
          href="/jobs?listing=9"
          onSelect={onSelect}
          nowMs={now}
        />
      </ul>,
    );
    const card = screen.getByTestId("result-card");
    expect(card).toHaveAttribute("data-selected", "true");
    const link = within(card).getByRole("link", { name: "Senior Android Engineer (m/w/d)" });
    expect(link).toHaveAttribute("href", "/jobs?listing=9");
    expect(link).toHaveAttribute("aria-current", "true");
    expect(card).toHaveTextContent("Nordlicht Mobility GmbH");
    expect(card).toHaveTextContent("Berlin · On-site");
    expect(card).toHaveTextContent("LinkedIn alert · 2d ago");

    await userEvent.click(link);
    expect(onSelect).toHaveBeenCalledWith(9);
    expect(fakeNavigation.router.push).not.toHaveBeenCalled();
  });

  it("hides a result only after a confirmation", async () => {
    const calls = serveApi({ "DELETE /api/v1/discovery/listings/{listing_id}": () => undefined });
    const onHidden = vi.fn();
    renderWithProviders(
      <ul>
        <ResultCard
          listing={makeListing({ id: 4 })}
          selected={false}
          href="/jobs?listing=4"
          onSelect={vi.fn()}
          nowMs={now}
          onHidden={onHidden}
        />
      </ul>,
    );
    await userEvent.click(screen.getByRole("button", { name: /^More actions/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Hide from results/ }));
    const dialog = await screen.findByRole("dialog", { name: "Hide this role?" });
    expect(callsTo(calls, "DELETE", "listings")).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: /Hide/ }));
    await waitFor(() => expect(onHidden).toHaveBeenCalledWith(4));
    expect(callsTo(calls, "DELETE", "listings")).toHaveLength(1);
  });
});

describe("SavedSearchesMenu", () => {
  function summary(id: number, overrides: Partial<SearchSummary> = {}): SearchSummary {
    const page = makeSearchPage({ search_id: id });
    return {
      id,
      criteria: page.criteria,
      query: `Search ${id}`,
      name: null,
      pinned: false,
      total: 3,
      data_origin: "fixture",
      run_count: 1,
      created_at: page.ran_at,
      last_run_at: page.ran_at,
      daily_enabled: false,
      daily_time: "07:00",
      timezone: "Europe/Berlin",
      next_run_at: null,
      last_new_count: 0,
      unseen_count: 0,
      last_viewed_at: null,
      runs: [],
      run_sources: [],
      daily_limit: 5,
      ...overrides,
    };
  }

  function server(initial: SearchSummary[]) {
    let searches = [...initial];
    const calls = serveApi({
      "GET /api/v1/discovery/searches": () =>
        [...searches].sort((a, b) => Number(b.pinned) - Number(a.pinned)),
      "PATCH /api/v1/discovery/searches/{search_id}": (call: FakeCall) => {
        const id = call.params?.path?.search_id;
        const body = call.body as Partial<SearchSummary>;
        searches = searches.map((s) => (s.id === id ? { ...s, ...body } : s));
        return searches.find((s) => s.id === id);
      },
      "DELETE /api/v1/discovery/searches/{search_id}": (call: FakeCall) => {
        searches = searches.filter((s) => s.id !== call.params?.path?.search_id);
        return undefined;
      },
    });
    return calls;
  }

  it("saves the search on screen under a name, opens, renames, unsaves and deletes", async () => {
    const calls = server([summary(5), summary(4, { name: "Android Berlin", pinned: true })]);
    const onOpen = vi.fn();
    renderWithProviders(<SavedSearchesMenu currentSearchId={5} onOpen={onOpen} />);

    const trigger = await screen.findByRole("button", { name: /Saved searches/ });
    await waitFor(() => expect(trigger).toHaveTextContent("1"));
    await userEvent.click(trigger);
    const panel = await screen.findByRole("dialog", { name: "Saved searches" });

    // Save the one on screen.
    const name = within(panel).getByRole("textbox", { name: "Save the search on screen as" });
    await userEvent.clear(name);
    await userEvent.type(name, "Kotlin roles");
    await userEvent.click(within(panel).getByRole("button", { name: "Save search" }));
    await waitFor(() =>
      expect(callsTo(calls, "PATCH", "searches")[0]?.body).toEqual({
        pinned: true,
        name: "Kotlin roles",
      }),
    );
    const saved = await within(panel).findByRole("list", { name: "Saved" });
    await waitFor(() => expect(within(saved).getAllByTestId("saved-search")).toHaveLength(2));

    // Open one: its results and criteria come back.
    await userEvent.click(within(saved).getByRole("button", { name: /^Android Berlin/ }));
    expect(onOpen).toHaveBeenCalledWith(4);

    await userEvent.click(trigger);
    const again = await screen.findByRole("dialog", { name: "Saved searches" });
    await userEvent.click(within(again).getByRole("button", { name: "Rename Android Berlin" }));
    const rename = within(again).getByRole("textbox", { name: "New name for Android Berlin" });
    await userEvent.clear(rename);
    await userEvent.type(rename, "Android, Berlin or remote");
    await userEvent.click(within(again).getByRole("button", { name: "Save name" }));
    await waitFor(() =>
      expect(callsTo(calls, "PATCH", "searches").at(-1)?.body).toEqual({
        name: "Android, Berlin or remote",
      }),
    );

    await userEvent.click(
      await within(again).findByRole("button", {
        name: "Remove Kotlin roles from saved searches",
      }),
    );
    await waitFor(() =>
      expect(callsTo(calls, "PATCH", "searches").at(-1)?.body).toEqual({ pinned: false }),
    );

    await userEvent.click(
      await within(again).findByRole("button", { name: "Delete Android, Berlin or remote" }),
    );
    await waitFor(() => expect(callsTo(calls, "DELETE", "searches")).toHaveLength(1));
    expect(callsTo(calls, "DELETE", "searches")[0]?.params?.path).toEqual({ search_id: 4 });
  });
});

describe("labels", () => {
  it("names each result's source the way the list shows it", () => {
    expect(resultSourceLabel({ provider: "linkedin", source_kind: "imported_alert" })).toBe(
      "LinkedIn alert",
    );
    expect(resultSourceLabel({ provider: "stepstone", source_kind: "imported_alert" })).toBe(
      "Stepstone alert",
    );
    expect(resultSourceLabel({ provider: "arbeitnow", source_kind: "live_search" })).toBe(
      "Arbeitnow",
    );
    expect(resultSourceLabel({ provider: "greenhouse", source_kind: "live_search" })).toBe(
      "Greenhouse",
    );
    expect(resultSourceLabel({ provider: "manual", source_kind: "manual_entry" })).toBe("Manual");
    expect(providerName("xing")).toBe("XING");
  });

  it("says how old a posting is in words", () => {
    const now = Date.parse("2026-12-01T12:00:00Z");
    expect(ageLabel("2026-12-01T11:59:40Z", now)).toBe("just now");
    expect(ageLabel("2026-12-01T11:15:00Z", now)).toBe("45m ago");
    expect(ageLabel("2026-12-01T07:00:00Z", now)).toBe("5h ago");
    expect(ageLabel("2026-11-28T12:00:00Z", now)).toBe("3d ago");
    expect(ageLabel("2026-11-10T12:00:00Z", now)).toBe("3w ago");
    expect(ageLabel(null, now)).toBeNull();
  });
});
