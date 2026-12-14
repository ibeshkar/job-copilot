import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { callsTo, makeOnboarding, renderSignedIn, serveApi } from "@/features/board/testing";
import type { Schemas } from "@/lib/api";
import { fakeNavigation } from "@/test/navigation";

import { MemoryView } from "./MemoryView";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);
beforeEach(() => fakeNavigation.reset("/memory"));

const PROFILE: Schemas["Profile"] = {
  name: "Ada Example",
  email: "ada@example.com",
  city: "Berlin",
  phone: "",
  linkedin: "",
  seniority: "senior",
  work_authorisation: "EU citizen",
  target_roles: ["AI Engineer"],
  locations: ["Berlin"],
  languages: ["English"],
};
const PREFERENCES: Schemas["Preferences"] = {
  tone: "concise",
  letter_length: "medium",
  letter_language: "English",
  deal_breakers: [],
};
const MEMORY = {
  documents: [],
  facts: [],
  is_empty: false,
  preferences: PREFERENCES,
  profile: PROFILE,
  style_rules: [],
} as unknown as Schemas["Memory"];

function setUp() {
  const unavailable = () => {
    throw new Error("not needed here");
  };
  return serveApi({
    "GET /api/v1/insights/memory": () => MEMORY,
    "GET /api/v1/profile": () => ({ profile: PROFILE, preferences: PREFERENCES, problems: {} }),
    "GET /api/v1/profile/onboarding": () => makeOnboarding({ has_preferences: true }),
    "GET /api/v1/documents": unavailable,
    "GET /api/v1/documents/index": unavailable,
    "GET /api/v1/insights/usage": unavailable,
    "GET /api/v1/auth/status": unavailable,
    "GET /api/v1/profile/demo": unavailable,
    "DELETE /api/v1/profile": () => undefined,
    "DELETE /api/v1/profile/preferences": () => PREFERENCES,
  });
}

describe("<MemoryView>", () => {
  it("groups what is stored, each with where it came from and how it is used", async () => {
    setUp();
    renderSignedIn(<MemoryView />);
    const toc = await screen.findByRole("navigation", { name: "On this page" });
    expect(
      within(toc)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual([
      "Profile",
      "Preferences",
      "Learned writing rules",
      "Documents",
      "Usage",
      "Delete all my data",
    ]);
    for (const id of ["profile", "facts", "preferences", "rules", "documents", "usage"]) {
      const section = screen.getByTestId(`memory-${id}`);
      expect(section, id).toHaveTextContent("Comes from");
      expect(section, id).toHaveTextContent("Used for");
    }
    // Confirmed facts sit inside the Profile group.
    expect(screen.getByTestId("memory-group-profile")).toContainElement(
      screen.getByTestId("memory-facts"),
    );
    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute(
      "href",
      "#documents",
    );
    expect(screen.getByTestId("memory-profile")).toHaveTextContent("AI Engineer");
  });

  it("keeps the confirmations for deleting the profile and resetting preferences", async () => {
    const user = userEvent.setup();
    const calls = setUp();
    renderSignedIn(<MemoryView />);
    await user.click(await screen.findByRole("button", { name: "Delete profile" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete your profile?" });
    expect(callsTo(calls, "DELETE", "/api/v1/profile")).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Delete profile" }));
    expect(callsTo(calls, "DELETE", "/api/v1/profile")).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Reset to defaults" }));
    const reset = await screen.findByRole("dialog", { name: "Reset writing preferences?" });
    await user.click(within(reset).getByRole("button", { name: "Reset preferences" }));
    expect(callsTo(calls, "DELETE", "/api/v1/profile/preferences")).toHaveLength(1);
  });
});
