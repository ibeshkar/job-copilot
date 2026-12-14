import { useQuery } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api";
import { renderWithProviders } from "@/test/render";

import { chatKeys, fetchChatTools, type ChatTool } from "./api";
import { callsTo, makeTool, serveApi } from "./testing";
import { enabledToolNames, ToolToggles } from "./ToolToggles";

function Harness() {
  const tools = useQuery<ChatTool[], ApiError>({
    queryKey: chatKeys.tools,
    queryFn: ({ signal }) => fetchChatTools(signal),
  });
  return (
    <>
      <ToolToggles tools={tools.data} loadError={tools.error} />
      <output data-testid="sent-with">{(enabledToolNames(tools.data) ?? []).join(",")}</output>
    </>
  );
}

describe("ToolToggles", () => {
  it("reflects the server's switches and saves a change on the server", async () => {
    const user = userEvent.setup();
    let tools = [
      makeTool({ name: "experience", label: "Search my experience" }),
      makeTool({ name: "tracker", label: "Update my tracker", needs_approval: true }),
      makeTool({ name: "salary", label: "Estimate salaries", available: false, enabled: false }),
    ];
    const calls = serveApi({
      "GET /api/v1/settings/tools": () => tools,
      "PUT /api/v1/settings/tools": (call) => {
        const enabled = (call.body as { enabled: string[] }).enabled;
        tools = tools.map((tool) => ({ ...tool, enabled: enabled.includes(tool.name) }));
        return tools;
      },
    });
    renderWithProviders(<Harness />);

    // The switches sit in a closed disclosure until the user opens it.
    // (jsdom does not open <details> on a click, so the test opens it directly.)
    expect(screen.getByText("Tools the copilot may use").tagName).toBe("SUMMARY");
    screen.getByTestId("tool-toggles").setAttribute("open", "");
    const experience = await screen.findByRole("switch", { name: /^Search my experience/ });
    const tracker = screen.getByRole("switch", { name: /^Update my tracker/ });
    const salary = screen.getByRole("switch", { name: /^Estimate salaries/ });
    expect(experience).toBeChecked();
    expect(tracker).toBeChecked();
    expect(tracker).toHaveAccessibleDescription(/Asks you before/);
    expect(salary).toBeDisabled(); // the server lacks what it needs
    expect(salary).not.toBeChecked();
    expect(salary).toHaveAccessibleDescription(/Not available on this server/);
    expect(screen.getByText(/2 of 2 on/)).toBeInTheDocument();

    await user.click(tracker);

    await waitFor(() => expect(tracker).not.toBeChecked());
    expect(callsTo(calls, "PUT", "/api/v1/settings/tools")[0]?.body).toEqual({
      enabled: ["experience"],
    });
    expect(screen.getByTestId("sent-with")).toHaveTextContent("experience");
    expect(screen.getByText(/1 of 2 on/)).toBeInTheDocument();
  });

  it("says in the closed summary that the switches didn't load, with Try again inside", async () => {
    const user = userEvent.setup();
    let retried = 0;
    const error = new ApiError({
      code: "api_unreachable",
      message: "The server can't be reached right now. Please try again in a moment.",
      status: 502,
      retryable: true,
    });
    renderWithProviders(
      <ToolToggles tools={undefined} loadError={error} onRetryLoad={() => (retried += 1)} />,
    );

    expect(screen.getByText("Tools the copilot may use").closest("summary")).toHaveTextContent(
      "Tools the copilot may use — couldn't load",
    );
    screen.getByTestId("tool-toggles").setAttribute("open", "");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(retried).toBe(1);
  });
});
