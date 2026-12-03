import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import { parseReturnOutcome } from "./return-codes";
import { ReturnNotice } from "./ReturnNotice";

function arriveAt(search: string) {
  window.history.replaceState(null, "", `/gmail${search}`);
  return parseReturnOutcome(new URLSearchParams(search));
}

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("<ReturnNotice> — coming back from Google", () => {
  it("says the mailbox is connected when the server agrees, and cleans the address", () => {
    const outcome = arriveAt("?gmail=connected");
    renderWithProviders(<ReturnNotice outcome={outcome} connected />);
    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("Gmail is connected");
    expect(notice).toHaveTextContent("Nothing has been imported yet");
    expect(window.location.pathname).toBe("/gmail");
    expect(window.location.search).toBe("");
  });

  it("does not claim success when no mailbox is connected", () => {
    const outcome = arriveAt("?gmail=connected");
    renderWithProviders(<ReturnNotice outcome={outcome} connected={false} />);
    expect(screen.queryByTestId("gmail-return-notice")).not.toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("explains a declined sign-in in plain words", () => {
    const outcome = arriveAt("?gmail=error&reason=gmail_oauth_denied");
    renderWithProviders(<ReturnNotice outcome={outcome} connected={false} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Gmail was not connected");
    expect(alert).toHaveTextContent("You did not allow the access on Google's screen");
    expect(window.location.search).toBe("");
  });

  it("explains a setup problem as the administrator's", () => {
    const outcome = arriveAt("?gmail=error&reason=gmail_token_key_missing");
    renderWithProviders(<ReturnNotice outcome={outcome} connected={false} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Gmail isn't set up on this server");
    expect(screen.getByRole("alert")).toHaveTextContent("The administrator has to finish it");
  });

  it("never renders text from the address", () => {
    const outcome = arriveAt(
      `?gmail=error&reason=${encodeURIComponent("<b>pwned</b> gmail_oauth_denied")}`,
    );
    const { container } = renderWithProviders(<ReturnNotice outcome={outcome} connected={false} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Connecting Gmail didn't work");
    expect(container.textContent).not.toContain("pwned");
    expect(container.querySelector("b")).toBeNull();
  });

  it("can be hidden, and renders nothing without an outcome", async () => {
    const user = userEvent.setup();
    const outcome = arriveAt("?gmail=error&reason=gmail_oauth_failed");
    const { unmount } = renderWithProviders(<ReturnNotice outcome={outcome} connected={false} />);
    await user.click(screen.getByRole("button", { name: "Hide this message" }));
    expect(screen.queryByTestId("gmail-return-notice")).not.toBeInTheDocument();
    unmount();

    renderWithProviders(<ReturnNotice outcome={null} connected />);
    expect(screen.queryByTestId("gmail-return-notice")).not.toBeInTheDocument();
  });
});
