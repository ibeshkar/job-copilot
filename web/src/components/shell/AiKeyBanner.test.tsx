import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import { okResult } from "@/test/fixtures";
import { createTestQueryClient, renderWithProviders } from "@/test/render";

import { AI_KEY_BANNER_TITLE, AiKeyBanner } from "./AiKeyBanner";

function serve(answers: { offline: boolean; key: { ok: boolean; message: string } }) {
  const paths: string[] = [];
  vi.spyOn(api, "GET").mockImplementation((async (path: string) => {
    paths.push(path);
    if (path === "/api/v1/auth/status") {
      return okResult({ offline_mode: answers.offline, registration_open: false });
    }
    if (path === "/api/v1/settings/ai-key") return okResult(answers.key);
    throw new Error(`unexpected ${path}`);
  }) as never);
  return paths;
}

describe("AiKeyBanner", () => {
  it("explains a missing or rejected key and links to Settings", async () => {
    serve({
      offline: false,
      key: { ok: false, message: "OpenRouter rejected your API key. Check OPENROUTER_API_KEY." },
    });
    renderWithProviders(<AiKeyBanner />);
    const banner = await screen.findByTestId("ai-key-banner");
    expect(banner).toHaveAttribute("role", "status");
    expect(banner).toHaveTextContent(AI_KEY_BANNER_TITLE);
    expect(banner).toHaveTextContent("OpenRouter rejected your API key.");
    expect(banner).toHaveTextContent("You can still browse and edit your saved jobs.");
    expect(screen.getByRole("link", { name: "Check the AI setup in Settings" })).toHaveAttribute(
      "href",
      "/settings",
    );
  });

  it("shows nothing while the key works", async () => {
    const paths = serve({ offline: false, key: { ok: true, message: "" } });
    renderWithProviders(<AiKeyBanner />);
    await waitFor(() => expect(paths).toContain("/api/v1/settings/ai-key"));
    expect(screen.queryByTestId("ai-key-banner")).not.toBeInTheDocument();
  });

  it("never shows in the offline demo", async () => {
    const paths = serve({ offline: true, key: { ok: false, message: "No key." } });
    renderWithProviders(<AiKeyBanner />);
    await waitFor(() => expect(paths).toContain("/api/v1/auth/status"));
    await waitFor(() => expect(paths).toContain("/api/v1/settings/ai-key"));
    expect(screen.queryByTestId("ai-key-banner")).not.toBeInTheDocument();
  });

  it("asks the server once, not again on every page", async () => {
    const paths = serve({ offline: false, key: { ok: false, message: "No key." } });
    const queryClient = createTestQueryClient();
    const first = renderWithProviders(<AiKeyBanner />, { queryClient });
    await screen.findByTestId("ai-key-banner");
    first.unmount();
    renderWithProviders(<AiKeyBanner />, { queryClient });
    expect(await screen.findByTestId("ai-key-banner")).toBeInTheDocument();
    expect(paths.filter((path) => path === "/api/v1/settings/ai-key")).toHaveLength(1);
  });
});
