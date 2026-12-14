import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { LogoKeyProvider } from "@/hooks";
import type { Schemas } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import { callsTo, renderSignedIn, serveApi, type FakeHandler } from "../board/testing";

import { logoSwitchBlocked, SettingsView } from "./SettingsView";

type Tool = Schemas["ToolOut"];

const OFFLINE_STATUS: Schemas["SettingsStatusOut"] = {
  ai_available: true,
  ai_configured: false,
  data_origin: "fixture",
  gmail_configured: false,
  model: "offline-stand-in",
  offline_mode: true,
  session_token_budget: 200000,
  token_encryption_configured: false,
  tracing_enabled: false,
  web_search_available: true,
  web_search_configured: false,
};

const MODEL: Schemas["ModelOut"] = {
  model: "openai/gpt-4o-mini",
  editable: false,
  temperature: 0.2,
  max_tokens: 2000,
  choices: [
    { id: "openai/gpt-4o-mini", input_usd_per_million: 0.15, output_usd_per_million: 0.6 },
    { id: "other/model", input_usd_per_million: null, output_usd_per_million: null },
  ],
};

const TOOLS: Tool[] = [
  {
    name: "read_posting",
    label: "📄 Read job postings",
    description: "Reads a posting you link.",
    available: true,
    enabled: true,
    default_enabled: true,
    needs_approval: false,
  },
  {
    name: "move_card",
    label: "🗂️ Move board cards",
    description: "Moves a card on your board.",
    available: true,
    enabled: false,
    default_enabled: false,
    needs_approval: true,
  },
  {
    name: "web_search",
    label: "🔎 Search the web",
    description: "Looks things up.",
    available: false,
    enabled: false,
    default_enabled: true,
    needs_approval: false,
  },
];

function setup(routes: Record<string, FakeHandler> = {}) {
  const calls = serveApi({
    "GET /api/v1/settings/status": () => OFFLINE_STATUS,
    "GET /api/v1/settings/ai-key": () => ({ ok: false, message: "No key is set." }),
    "GET /api/v1/settings/model": () => MODEL,
    "GET /api/v1/settings/tools": () => TOOLS,
    // P9: the timezone daily searches run in (Account section).
    "GET /api/v1/discovery/timezone": () => ({ timezone: "Europe/Berlin", default: true }),
    "PUT /api/v1/discovery/timezone": ({ body }) => ({
      timezone: (body as { timezone: string }).timezone,
      default: false,
    }),
    "PUT /api/v1/settings/tools": ({ body }) => {
      const enabled = (body as { enabled: string[] | null }).enabled;
      return TOOLS.map((tool) => ({
        ...tool,
        enabled: enabled === null ? tool.default_enabled : enabled.includes(tool.name),
      }));
    },
    ...routes,
  });
  renderSignedIn(<SettingsView />);
  return calls;
}

describe("SettingsView", () => {
  it("shows the account and offers sign out", () => {
    setup();
    const account = screen.getByTestId("settings-account");
    expect(account).toHaveTextContent("Ada Example");
    expect(account).toHaveTextContent("ada@example.com");
    expect(within(account).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("shows the timezone of daily searches and stores a new one", async () => {
    const calls = setup();
    const setting = await screen.findByTestId("timezone-setting");
    await waitFor(() =>
      expect(setting).toHaveTextContent(
        "Not chosen yet: daily searches run in Europe/Berlin time.",
      ),
    );
    const select = within(setting).getByRole("combobox", { name: "Timezone for daily searches" });
    await waitFor(() => expect(select).toHaveValue("Europe/Berlin"));
    await userEvent.clear(select);
    await userEvent.type(select, "Pacific/Auck");
    await userEvent.click(await screen.findByRole("option", { name: "Pacific/Auckland" }));
    await waitFor(() =>
      expect(callsTo(calls, "PUT", "/api/v1/discovery/timezone")).toHaveLength(1),
    );
    expect(callsTo(calls, "PUT", "/api/v1/discovery/timezone")[0]?.body).toEqual({
      timezone: "Pacific/Auckland",
      only_if_unset: false,
    });
    await waitFor(() =>
      expect(setting).toHaveTextContent("A saved search checked daily at 07:00 runs at 07:00"),
    );
  });

  it("offline mode: says so and labels AI and search as stand-ins; the rest is not configured", async () => {
    setup();
    expect(await screen.findByTestId("status-offline")).toHaveTextContent("On: sample data");
    expect(screen.getByTestId("status-ai")).toHaveTextContent("Offline stand-in");
    expect(screen.getByTestId("status-web_search")).toHaveTextContent("Offline stand-in");
    expect(screen.getByTestId("status-gmail")).toHaveTextContent("Sample mailbox");
    expect(screen.getByTestId("status-token_encryption")).toHaveTextContent("Not configured");
    expect(screen.getByTestId("status-tracing")).toHaveTextContent("Off");
    // Offline: no key check is shown, since nothing is sent to the AI service.
    expect(screen.queryByText(/Key check/)).not.toBeInTheDocument();
  });

  it("live mode: shows the result of the server's key check beside the AI row", async () => {
    setup({
      "GET /api/v1/settings/status": () => ({
        ...OFFLINE_STATUS,
        offline_mode: false,
        data_origin: "live",
        ai_configured: true,
        ai_available: true,
      }),
      "GET /api/v1/settings/ai-key": () => ({ ok: true, message: "" }),
    });
    expect(await screen.findByTestId("status-offline")).toHaveTextContent("Off: live");
    const ai = screen.getByTestId("status-ai");
    expect(ai).toHaveTextContent("Configured");
    await waitFor(() =>
      expect(ai).toHaveTextContent("Key check: the AI service accepts the server's key."),
    );
  });

  it("never offers a field for a key", async () => {
    setup();
    await screen.findByTestId("status-ai");
    // No form field is labelled with "key" (the section "AI model and key" is a heading).
    const fields = screen
      .queryAllByLabelText(/key/i)
      .filter((element) => element.matches("input, textarea, select"));
    expect(fields).toEqual([]);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("shows the model read-only with its prices", async () => {
    setup();
    expect(await screen.findByTestId("model-name")).toHaveTextContent("openai/gpt-4o-mini");
    const table = screen.getByRole("table");
    expect(within(table).getByRole("rowheader", { name: "openai/gpt-4o-mini (in use)" }));
    expect(table).toHaveTextContent("$0.15");
    expect(table).toHaveTextContent("–");
    // No model picker anywhere outside the Account section's timezone choice (P9).
    const pickers = screen
      .queryAllByRole("combobox")
      .filter((element) => !screen.getByTestId("timezone-setting").contains(element));
    expect(pickers).toEqual([]);
    expect(
      within(screen.getByTestId("settings-model")).queryByRole("combobox"),
    ).not.toBeInTheDocument();
  });

  it("tool switches: emoji-free labels, unavailable tools disabled, a toggle saves the new set", async () => {
    const calls = setup();
    const read = await screen.findByRole("switch", { name: /^Read job postings/ });
    const move = screen.getByRole("switch", { name: /^Move board cards/ });
    const search = screen.getByRole("switch", { name: /^Search the web/ });
    expect(read).toBeChecked();
    expect(move).not.toBeChecked();
    expect(search).toBeDisabled();
    expect(screen.getByText(/Asks you before it acts/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset to defaults" })).toBeDisabled();

    await userEvent.click(move);
    await waitFor(() =>
      expect(callsTo(calls, "PUT", "/api/v1/settings/tools")[0]?.body).toEqual({
        enabled: ["read_posting", "move_card"],
      }),
    );
    await waitFor(() => expect(move).toBeChecked());

    await userEvent.click(screen.getByRole("button", { name: "Reset to defaults" }));
    await waitFor(() =>
      expect(callsTo(calls, "PUT", "/api/v1/settings/tools")[1]?.body).toEqual({ enabled: null }),
    );
  });

  it("a refused save shows the problem and re-reads the switches", async () => {
    const calls = setup({
      "PUT /api/v1/settings/tools": () => {
        throw apiError(422, { code: "invalid_input", message: "Unknown tool." });
      },
    });
    await userEvent.click(await screen.findByRole("switch", { name: /^Move board cards/ }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The tool switches were not saved");
    expect(alert).toHaveTextContent("Unknown tool.");
    await waitFor(() =>
      expect(callsTo(calls, "GET", "/api/v1/settings/tools").length).toBeGreaterThan(1),
    );
  });

  it("shows a retry when the server's status can't be loaded", async () => {
    setup({
      "GET /api/v1/settings/status": () => {
        throw apiError(503, { message: "The server is starting." });
      },
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the server's status");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("has the six sections, and links to the pages where things are managed", () => {
    setup();
    const toc = screen.getByRole("navigation", { name: "Settings sections" });
    expect(
      within(toc)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual([
      "Account",
      "AI model and key",
      "Tools",
      "Company logos",
      "Gmail",
      "Data and privacy",
    ]);
    const gmail = screen.getByTestId("settings-gmail");
    expect(within(gmail).getByRole("link", { name: "Gmail connection" })).toHaveAttribute(
      "href",
      "/gmail?view=settings",
    );
    const privacy = screen.getByTestId("settings-privacy");
    expect(within(privacy).getByRole("link", { name: "Job sources" })).toHaveAttribute(
      "href",
      "/jobs/sources",
    );
    expect(within(privacy).getByRole("link", { name: "What is stored about me" })).toHaveAttribute(
      "href",
      "/memory",
    );
    expect(
      within(screen.getByTestId("settings-logos")).getByTestId("company-logos-switch"),
    ).toBeInTheDocument();
  });
});

describe("company logos switch", () => {
  it("says why logos are off in offline mode or without a key, and keeps the switch off", () => {
    expect(logoSwitchBlocked("pk_test_123", true)).toMatch(/offline mode/);
    expect(logoSwitchBlocked(null, false)).toMatch(/not set up on this server/);
    expect(logoSwitchBlocked("pk_test_123", false)).toBeNull();
  });

  function renderWithKey(display: { company_logos: boolean | null }) {
    const calls = serveApi({
      "GET /api/v1/auth/status": () => ({ offline_mode: false }),
      "GET /api/v1/settings/status": () => ({ ...OFFLINE_STATUS, offline_mode: false }),
      "GET /api/v1/settings/ai-key": () => ({ ok: true, message: "" }),
      "GET /api/v1/settings/model": () => MODEL,
      "GET /api/v1/settings/tools": () => TOOLS,
      "GET /api/v1/settings/display": () => display,
      "PUT /api/v1/settings/display": ({ body }) => body as { company_logos: boolean },
    });
    renderSignedIn(
      <LogoKeyProvider value="pk_test_123">
        <SettingsView />
      </LogoKeyProvider>,
    );
    return calls;
  }

  it("is on by default with a key online, and saves the user's choice", async () => {
    const calls = renderWithKey({ company_logos: null });
    const toggle = await screen.findByRole("switch", { name: /Show company logos/ });
    await waitFor(() => expect(toggle).toBeEnabled());
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);
    await waitFor(() => expect(callsTo(calls, "PUT", "/api/v1/settings/display")).toHaveLength(1));
    expect(callsTo(calls, "PUT", "/api/v1/settings/display")[0]?.body).toEqual({
      company_logos: false,
    });
    await waitFor(() => expect(toggle).not.toBeChecked());
  });

  it("is disabled and off without a key", async () => {
    setup();
    const toggle = await screen.findByRole("switch", { name: /Show company logos/ });
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
  });
});
