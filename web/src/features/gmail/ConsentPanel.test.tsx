import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { ConsentPanel } from "./ConsentPanel";
import { leaveForGoogle } from "./navigation";
import type * as NavigationModule from "./navigation";
import {
  connectedStatus,
  consentRoute,
  makeStatus,
  mockApi,
  P,
  SCOPE,
  type CallInit,
  type Routes,
} from "./test-utils";

vi.mock("./navigation", async (original) => ({
  ...(await original<typeof NavigationModule>()),
  leaveForGoogle: vi.fn(),
}));

const GOOGLE_URL = "https://accounts.google.com/o/oauth2/v2/auth?client_id=abc&state=xyz";

function routes(extra: Routes = {}): Routes {
  return {
    GET: { [P.consent]: consentRoute(), ...extra.GET },
    POST: {
      [P.oauthStart]: { authorization_url: GOOGLE_URL, expires_at: "2026-12-02T08:00:00Z" },
      ...extra.POST,
    },
  };
}

const connectButton = () => screen.getByRole("button", { name: "Connect Gmail" });
const consentBox = () => screen.getByRole("checkbox", { name: /I have read this/ });

beforeEach(() => {
  vi.mocked(leaveForGoogle).mockClear();
});

describe("<ConsentPanel> — what is shown before connecting", () => {
  it("shows the explanation the API returned: scope, what is read, stored, never done, period", async () => {
    mockApi(routes());
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);

    expect(
      await screen.findByRole("heading", { level: 2, name: "Before you connect" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "The access: Read-only access to Gmail" }),
    ).toBeVisible();
    expect(screen.getByText(SCOPE)).toBeVisible();
    expect(screen.getByText(/it cannot send, delete or change anything/)).toBeVisible();
    for (const name of [
      "What is read",
      "What is stored",
      "What never happens",
      "How mail is processed",
    ]) {
      expect(screen.getByRole("heading", { level: 3, name })).toBeVisible();
    }
    expect(screen.getByText(/German and English/)).toBeVisible();
    expect(screen.getByText("No attachment is stored.")).toBeVisible();
    expect(screen.getByText("Fixed rules on this server. No AI model reads mail.")).toBeVisible();
    expect(screen.getByTestId("gmail-window-text")).toHaveTextContent(
      "Mail from 2026-09-03 until now, and new mail",
    );
    // The default start date the server chose is shown in the picker.
    expect(screen.getByLabelText("From")).toHaveValue("2026-09-03");
    expect(screen.getByLabelText("Until (optional)")).toHaveValue("");
  });

  it("the consent checkbox gates the primary action", async () => {
    const user = userEvent.setup();
    const api = mockApi(routes());
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");

    expect(connectButton()).toBeDisabled();
    expect(screen.getByText("Tick the box above to continue.")).toBeVisible();
    await user.click(connectButton());
    expect(api.to("POST", P.oauthStart)).toHaveLength(0);

    await user.click(consentBox());
    expect(connectButton()).toBeEnabled();
    await user.click(consentBox());
    expect(connectButton()).toBeDisabled();
  });

  it("the explanation follows the selected period, and a new period needs a new confirmation", async () => {
    const user = userEvent.setup();
    const api = mockApi(routes());
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");
    await user.click(consentBox());
    expect(connectButton()).toBeEnabled();

    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-08-01" } });
    expect(await screen.findByText("Mail from 2026-08-01 until now, and new mail")).toBeVisible();
    expect(consentBox()).not.toBeChecked();
    expect(connectButton()).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Until (optional)"), {
      target: { value: "2026-10-01" },
    });
    expect(
      await screen.findByText("Mail from 2026-08-01 until 2026-10-01 (exclusive)"),
    ).toBeVisible();
    const asked = api.to("GET", P.consent).map((call) => call.init.params?.query);
    expect(asked).toContainEqual({ window_after: "2026-08-01", window_before: "2026-10-01" });
  });

  it("shows the server's message for a period it refuses and keeps the action closed", async () => {
    mockApi(
      routes({
        GET: {
          [P.consent]: (init: CallInit) => {
            if (init.params?.query?.window_after === "2031-01-01") {
              throw apiError(400, {
                code: "invalid_input",
                message: "The start date can't be in the future.",
                fields: { window_after: "The start date can't be in the future." },
              });
            }
            return consentRoute()(init);
          },
        },
      }),
    );
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");

    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2031-01-01" } });
    expect(await screen.findByText("The start date can't be in the future.")).toBeVisible();
    expect(screen.getByTestId("gmail-window-text")).toHaveTextContent(
      "Choose a valid period to continue.",
    );
    // The rest of the explanation stays on screen.
    expect(screen.getByRole("heading", { level: 3, name: "What is read" })).toBeVisible();
    expect(consentBox()).toBeDisabled();
    expect(connectButton()).toBeDisabled();
  });
});

describe("<ConsentPanel> — connecting", () => {
  it("Google: starts the sign-in for the shown period and opens the returned Google address", async () => {
    const user = userEvent.setup();
    const api = mockApi(routes());
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");

    await user.click(consentBox());
    await user.click(connectButton());

    await waitFor(() => expect(leaveForGoogle).toHaveBeenCalledTimes(1));
    expect(leaveForGoogle).toHaveBeenCalledWith(GOOGLE_URL);
    expect(api.to("POST", P.oauthStart)[0]?.init.body).toEqual({
      window_after: "2026-09-03",
      window_before: null,
      consent_acknowledged: true,
    });
    expect(api.to("POST", P.fixtureConnect)).toHaveLength(0);
  });

  it("never opens an address that is not Google's sign-in page", async () => {
    const user = userEvent.setup();
    mockApi(
      routes({
        POST: {
          [P.oauthStart]: {
            authorization_url: "https://accounts.google.com.evil.example/o/oauth2/v2/auth",
            expires_at: "2026-12-02T08:00:00Z",
          },
        },
      }),
    );
    renderWithProviders(<ConsentPanel status={makeStatus()} mode="google" onRecheck={() => {}} />);
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");
    await user.click(consentBox());
    await user.click(connectButton());

    expect(await screen.findByText("The sign-in could not be opened")).toBeVisible();
    expect(leaveForGoogle).not.toHaveBeenCalled();
  });

  it("offline mode: connects the sample mailbox and labels it as fixture data", async () => {
    const user = userEvent.setup();
    const connected = connectedStatus({ data_origin: "fixture", offline_mode: true });
    const api = mockApi(
      routes({
        GET: { [P.consent]: consentRoute({ data_origin: "fixture" }) },
        POST: { [P.fixtureConnect]: connected },
      }),
    );
    renderWithProviders(
      <ConsentPanel
        status={makeStatus({ offline_mode: true, fixture_available: true, configured: false })}
        mode="fixture"
        onRecheck={() => {}}
      />,
    );
    await screen.findByText("Mail from 2026-09-03 until now, and new mail");
    expect(screen.getByText("Fixture data")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Connect Gmail" })).not.toBeInTheDocument();

    const button = screen.getByRole("button", {
      name: "Connect the sample mailbox (fixture data)",
    });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-08-15" } });
    await screen.findByText("Mail from 2026-08-15 until now, and new mail");
    await user.click(consentBox());
    await user.click(button);

    await waitFor(() => expect(api.to("POST", P.fixtureConnect)).toHaveLength(1));
    expect(api.to("POST", P.fixtureConnect)[0]?.init.body).toEqual({
      window_after: "2026-08-15",
      window_before: null,
      consent_acknowledged: true,
    });
    expect(api.to("POST", P.oauthStart)).toHaveLength(0);
    expect(leaveForGoogle).not.toHaveBeenCalled();
  });

  it("not configured: says the administrator has to set it up, lists the settings, no dead button", async () => {
    const user = userEvent.setup();
    const onRecheck = vi.fn();
    mockApi(routes());
    renderWithProviders(
      <ConsentPanel
        status={makeStatus({
          configured: false,
          missing_settings: ["GOOGLE_CLIENT_ID", "TOKEN_ENCRYPTION_KEY"],
        })}
        mode="unavailable"
        onRecheck={onRecheck}
      />,
    );
    const setup = await screen.findByTestId("gmail-setup-needed");
    expect(
      within(setup).getByText("The administrator has not set up Gmail on this server"),
    ).toBeVisible();
    const missing = within(setup).getByRole("list", { name: "Missing server settings" });
    expect(
      within(missing)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["GOOGLE_CLIENT_ID", "TOKEN_ENCRYPTION_KEY"]);
    // The explanation is still readable; there is nothing to tick or press that would fail.
    expect(screen.getByRole("heading", { level: 3, name: "What is read" })).toBeVisible();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Connect/ })).not.toBeInTheDocument();

    await user.click(within(setup).getByRole("button", { name: "Check again" }));
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it.each(["gmail_not_configured", "gmail_token_key_missing"])(
    "a %s answer to Connect turns into the setup state",
    async (code) => {
      const user = userEvent.setup();
      mockApi(
        routes({
          POST: {
            [P.oauthStart]: () => {
              throw apiError(503, { code, message: "Gmail isn't set up on this server." });
            },
          },
        }),
      );
      renderWithProviders(
        <ConsentPanel
          status={makeStatus({ missing_settings: ["TOKEN_ENCRYPTION_KEY"] })}
          mode="google"
          onRecheck={() => {}}
        />,
      );
      await screen.findByText("Mail from 2026-09-03 until now, and new mail");
      await user.click(consentBox());
      await user.click(connectButton());

      const setup = await screen.findByTestId("gmail-setup-needed");
      expect(within(setup).getByText("Gmail isn't set up on this server.")).toBeVisible();
      expect(within(setup).getByText("TOKEN_ENCRYPTION_KEY")).toBeVisible();
      expect(screen.queryByRole("button", { name: "Connect Gmail" })).not.toBeInTheDocument();
      expect(leaveForGoogle).not.toHaveBeenCalled();
    },
  );

  it("reconnect: starts from the mailbox's period and names the action Reconnect", async () => {
    mockApi(routes());
    const status = connectedStatus({
      state: "reconnect_needed",
      connected: false,
      reconnect_needed: true,
      window_after: "2026-07-01",
      window_before: "2026-11-01",
    });
    renderWithProviders(
      <ConsentPanel status={status} mode="google" purpose="reconnect" onRecheck={() => {}} />,
    );
    expect(
      await screen.findByText("Mail from 2026-07-01 until 2026-11-01 (exclusive)"),
    ).toBeVisible();
    expect(screen.getByRole("heading", { level: 2, name: "Before you reconnect" })).toBeVisible();
    expect(screen.getByLabelText("From")).toHaveValue("2026-07-01");
    expect(screen.getByLabelText("Until (optional)")).toHaveValue("2026-11-01");
    expect(screen.getByRole("button", { name: "Reconnect Gmail" })).toBeDisabled();
  });
});
