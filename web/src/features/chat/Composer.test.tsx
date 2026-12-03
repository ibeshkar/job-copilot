import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

import { Composer, SEND_HINT, type ComposerProps } from "./Composer";
import "./testing"; // jsdom stubs the autosizing textarea needs

function Harness(props: Partial<ComposerProps> & { initial?: string }) {
  const [value, setValue] = useState(props.initial ?? "");
  return <Composer value={value} onChange={setValue} onSend={vi.fn()} {...props} />;
}

const box = () => screen.getByRole("textbox", { name: "Message to the copilot" });
const sendButton = () => screen.getByRole("button", { name: "Send" });

describe("Composer", () => {
  it("sends with Enter and starts a new line with Shift+Enter", async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    renderWithProviders(<Harness onSend={onSend} />);
    expect(box()).toHaveAccessibleDescription(SEND_HINT);

    await user.type(box(), "First line{Shift>}{Enter}{/Shift}second line");
    expect(onSend).not.toHaveBeenCalled();
    expect(box()).toHaveValue("First line\nsecond line");

    await user.keyboard("{Enter}");
    expect(onSend).toHaveBeenCalledExactlyOnceWith("First line\nsecond line");
  });

  it("does not send an empty message", async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    renderWithProviders(<Harness onSend={onSend} />);
    expect(sendButton()).toBeDisabled();
    await user.type(box(), "   {Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("is disabled with the reason while something blocks sending", () => {
    const onSend = vi.fn();
    renderWithProviders(
      <Harness
        initial="typed before"
        onSend={onSend}
        blockedReason="Approve or decline the request above first."
      />,
    );
    expect(box()).toBeDisabled();
    expect(sendButton()).toBeDisabled();
    expect(box()).toHaveAccessibleDescription("Approve or decline the request above first.");
    const note = screen.getByTestId("composer-note");
    expect(note).toHaveAttribute("role", "status");
    expect(note).toHaveAttribute("data-blocked", "true");
  });

  it("shows why a message was refused under the box and keeps the text", () => {
    renderWithProviders(
      <Harness
        initial="hi"
        error={apiError(422, {
          code: "invalid_input",
          message: "Some of the details aren't valid.",
          fields: { text: "Please write a little more." },
        })}
      />,
    );
    expect(box()).toHaveValue("hi");
    expect(box()).toBeInvalid();
    expect(screen.getByText("Please write a little more.")).toBeInTheDocument();
  });

  it("refuses a message longer than the server accepts", async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    renderWithProviders(<Harness initial={"x".repeat(21)} maxChars={20} onSend={onSend} />);
    expect(screen.getByText("This message is too long (21 of 20 characters).")).toBeInTheDocument();
    expect(sendButton()).toBeDisabled();
    await user.type(box(), "{Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });
});
