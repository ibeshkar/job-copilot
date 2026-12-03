import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { SourcesView } from "./SourcesView";
import { makePortal, makeSearchPage, makeSource } from "./testData";
import { callsTo, serveApi, type FakeCall } from "./testApi";
import type { AlertFixtureImport, Source, Sources } from "./types";

const PORTAL_LINKS = makeSearchPage().portal_links;

function fakeServer(options: { offline?: boolean; boards?: Source[]; imported?: boolean } = {}) {
  const offline = options.offline ?? false;
  const state: Sources = {
    offline_mode: offline,
    data_origin: offline ? "fixture" : "live",
    sources: [
      makeSource({ data_origin: offline ? "fixture" : "live" }),
      ...(options.boards ?? []),
      makePortal("linkedin"),
      makePortal("stepstone"),
      makePortal("xing"),
    ],
    greenhouse: {
      docs_url: "https://docs.greenhouse.io/job-board.html",
      coverage: "One company per board: only the jobs of the companies you add.",
      token_pattern: "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
      token_hint: "The company's name in its Greenhouse careers link.",
      fixture_boards: offline ? ["nordlicht"] : [],
    },
  };
  const patch = (id: string, change: Partial<Source>): Source => {
    state.sources = state.sources.map((source) =>
      source.id === id ? { ...source, ...change } : source,
    );
    return state.sources.find((source) => source.id === id) as Source;
  };
  let imports = options.imported ? 1 : 0;
  const calls = serveApi({
    "GET /api/v1/discovery/sources": () => ({ ...state }),
    "GET /api/v1/auth/status": () => ({ registration_open: false, offline_mode: offline }),
    "GET /api/v1/discovery/searches": () => [],
    "POST /api/v1/discovery/portal-links": () => PORTAL_LINKS,
    "PATCH /api/v1/discovery/sources/arbeitnow": (call: FakeCall) =>
      patch("arbeitnow", { enabled: (call.body as { enabled: boolean }).enabled }),
    "PUT /api/v1/discovery/sources/{portal}/alerts": (call: FakeCall) =>
      patch(String(call.params?.path?.portal), {
        alerts_opt_in: (call.body as { enabled: boolean }).enabled,
        alerts_opt_in_at: "2026-12-01T19:00:00Z",
      }),
    "POST /api/v1/discovery/sources/greenhouse/boards": (call: FakeCall) => {
      const token = (call.body as { board_token: string }).board_token;
      if (token !== "nordlicht") {
        throw apiError(422, {
          code: "board_not_found",
          message: `No public Greenhouse job board named '${token}'.`,
        });
      }
      const board = makeSource({
        id: "greenhouse:nordlicht",
        source: "greenhouse",
        name: "Nordlicht Mobility (Greenhouse board)",
        access: "public_company_feed",
        board_token: "nordlicht",
        company: "Nordlicht Mobility",
        coverage: "Only jobs of Nordlicht Mobility (one company's Greenhouse board).",
      });
      state.sources = [state.sources[0] as Source, board, ...state.sources.slice(1)];
      return board;
    },
    "POST /api/v1/discovery/alerts/import-fixtures": (): AlertFixtureImport => {
      imports += 1;
      const first = imports === 1;
      return {
        data_origin: "fixture",
        created: first ? 3 : 0,
        updated: 0,
        results: [
          {
            portal: "linkedin",
            message_id: "li-1",
            subject: "3 neue Jobs für Android Entwickler",
            language: "de",
            status: first ? "imported" : "already_imported",
            created: first ? 3 : 0,
            updated: 0,
            skipped: 0,
            flagged: 0,
          },
          {
            portal: "xing",
            message_id: "xi-1",
            subject: "New jobs for you",
            language: "en",
            status: "opt_in_required",
            created: 0,
            updated: 0,
            skipped: 0,
            flagged: 0,
          },
        ],
      };
    },
  });
  return { calls };
}

describe("SourcesView", () => {
  it("describes the live sources: access, coverage, credit, company-specific boards", async () => {
    fakeServer({
      boards: [
        makeSource({
          id: "greenhouse:nordlicht",
          source: "greenhouse",
          name: "Nordlicht Mobility (Greenhouse board)",
          access: "public_company_feed",
          board_token: "nordlicht",
          company: "Nordlicht Mobility",
          coverage: "Only jobs of Nordlicht Mobility (one company's Greenhouse board).",
          last_success_at: "2026-12-01T18:55:16Z",
          last_result_count: 5,
        }),
      ],
    });
    renderWithProviders(<SourcesView />);

    const arbeitnow = await screen.findByTestId("source-arbeitnow");
    expect(within(arbeitnow).getByTestId("access-badge")).toHaveTextContent(
      "Open API, no key needed",
    );
    expect(arbeitnow).toHaveTextContent("Not a full market search");
    expect(arbeitnow).toHaveTextContent("Last successful fetch: none yet");
    expect(within(arbeitnow).getByTestId("attribution")).toHaveTextContent(
      "Job data from Arbeitnow",
    );
    expect(within(arbeitnow).getByRole("switch", { name: /^Search Arbeitnow/ })).toBeChecked();

    const greenhouse = screen.getByTestId("source-greenhouse");
    expect(greenhouse).toHaveTextContent("Company-specific coverage");
    const board = within(greenhouse).getByTestId("greenhouse-board");
    expect(board).toHaveTextContent("Only jobs of Nordlicht Mobility");
    expect(board).toHaveTextContent("(5 listings)");
    expect(within(board).getByRole("switch", { name: /^Search Nordlicht Mobility/ })).toBeChecked();
    expect(
      within(board).getByRole("button", { name: "Remove the board of Nordlicht Mobility" }),
    ).toBeVisible();
    // No offline mode: nothing about sample emails.
    expect(screen.queryByTestId("fixture-import")).toBeNull();
    expect(screen.queryByRole("button", { name: /Import sample alert emails/ })).toBeNull();
  });

  it("is plain about the portals: no live search, the documented access, XING unverified", async () => {
    fakeServer();
    renderWithProviders(<SourcesView />);

    const linkedin = await screen.findByTestId("source-linkedin");
    expect(within(linkedin).getByTestId("access-badge")).toHaveTextContent(
      "Partner credentials required",
    );
    expect(within(linkedin).getByTestId("no-live-search")).toHaveTextContent(
      "No integrated live search",
    );
    expect(linkedin).toHaveTextContent("This app does not search LinkedIn");
    expect(within(linkedin).queryByTestId("access-unverified")).toBeNull();

    const stepstone = screen.getByTestId("source-stepstone");
    expect(within(stepstone).getByTestId("access-badge")).toHaveTextContent("No public search API");

    const xing = screen.getByTestId("source-xing");
    expect(within(xing).getByTestId("access-badge")).toHaveTextContent(
      "Access terms could not be verified",
    );
    expect(within(xing).getByTestId("access-unverified")).toHaveTextContent(
      "XING's access terms could not be verified.",
    );
    expect(xing).toHaveTextContent("the provider's pages could not be opened");

    // Alert import: off by default, needs Gmail, one switch per portal.
    for (const card of [linkedin, stepstone, xing]) {
      expect(within(card).getByRole("switch")).not.toBeChecked();
      expect(within(card).getByRole("link", { name: "Connect or check Gmail" })).toHaveAttribute(
        "href",
        "/gmail",
      );
      expect(within(card).getByTestId("alert-state")).toHaveTextContent("Alert import is off.");
    }

    // The link to the portal is navigation for the user, and says so.
    const link = await within(xing).findByRole("link", { name: /Continue searching on XING/ });
    expect(link).toHaveAttribute(
      "href",
      "https://www.xing.com/jobs/search?keywords=Senior+Android+Engineer&location=Berlin",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(within(xing).getByTestId("portal-link")).toHaveTextContent(
      "A link for you to open, not a search result.",
    );
  });

  it("switches the alert import of one portal on without touching the others", async () => {
    const { calls } = fakeServer();
    renderWithProviders(<SourcesView />);
    const stepstone = await screen.findByTestId("source-stepstone");
    await userEvent.click(
      within(stepstone).getByRole("switch", { name: /^Import Stepstone job-alert emails/ }),
    );

    await waitFor(() => expect(callsTo(calls, "PUT", "/alerts")).toHaveLength(1));
    const put = callsTo(calls, "PUT", "/alerts")[0];
    expect(put?.params?.path).toEqual({ portal: "stepstone" });
    expect(put?.body).toEqual({ enabled: true });
    await waitFor(() =>
      expect(within(screen.getByTestId("source-stepstone")).getByRole("switch")).toBeChecked(),
    );
    expect(within(screen.getByTestId("source-linkedin")).getByRole("switch")).not.toBeChecked();
    expect(within(screen.getByTestId("source-xing")).getByRole("switch")).not.toBeChecked();
  });

  it("adds a company board and shows validation errors at the field", async () => {
    const { calls } = fakeServer({ offline: true });
    renderWithProviders(<SourcesView />);
    const greenhouse = await screen.findByTestId("source-greenhouse");
    const field = within(greenhouse).getByRole("textbox", { name: "Greenhouse board token" });
    const add = within(greenhouse).getByRole("button", { name: "Add board" });
    expect(greenhouse).toHaveTextContent("Offline mode only knows the sample board: nordlicht.");

    // Not a token: caught at the field, nothing sent.
    await userEvent.type(field, "no such board!");
    await userEvent.click(add);
    expect(field).toHaveAccessibleDescription(/letters, digits, - or _/);
    expect(field).toBeInvalid();
    expect(callsTo(calls, "POST", "/boards")).toHaveLength(0);

    // A token Greenhouse does not know: the server's message, at the field.
    await userEvent.clear(field);
    await userEvent.type(field, "doesnotexist");
    await userEvent.click(add);
    await waitFor(() =>
      expect(field).toHaveAccessibleDescription(
        /No public Greenhouse job board named 'doesnotexist'/,
      ),
    );
    expect(within(greenhouse).queryByRole("alert")).toBeNull();

    await userEvent.clear(field);
    await userEvent.type(field, "nordlicht");
    await userEvent.click(add);
    const board = await within(greenhouse).findByTestId("greenhouse-board");
    expect(board).toHaveTextContent("Only jobs of Nordlicht Mobility");
    expect(within(greenhouse).getByTestId("board-added")).toHaveTextContent(
      "Added: Nordlicht Mobility (Greenhouse board).",
    );
    expect(field).toHaveValue("");
  });

  it("offline mode: imports the sample alert emails and says when nothing was new", async () => {
    const { calls } = fakeServer({ offline: true });
    renderWithProviders(<SourcesView />);
    const section = await screen.findByTestId("fixture-import");
    expect(screen.getByTestId("offline-sources-note")).toHaveTextContent("Offline mode.");
    const button = within(section).getByRole("button", {
      name: "Import sample alert emails (fixture data)",
    });

    await userEvent.click(button);
    const result = within(section).getByTestId("fixture-import-result");
    await waitFor(() => expect(result).toHaveTextContent("3 new listings, 0 updated."));
    expect(result).toHaveTextContent("Switch on alert import for XING above");
    const rows = within(within(section).getByTestId("fixture-import-table")).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("LinkedIn");
    expect(rows[1]).toHaveTextContent("Imported");
    expect(rows[2]).toHaveTextContent("Not imported: alert import is switched off");

    // A second import adds nothing, and the screen says so.
    await userEvent.click(button);
    await waitFor(() => expect(result).toHaveTextContent("Nothing new was added."));
    expect(within(section).getByTestId("fixture-import-table")).toHaveTextContent(
      "Already imported",
    );
    expect(callsTo(calls, "POST", "/import-fixtures")).toHaveLength(2);
    expect(
      within(section).getByRole("link", { name: "See the imported listings" }),
    ).toHaveAttribute("href", "/jobs?view=saved&source_kind=imported_alert");
  });
});
