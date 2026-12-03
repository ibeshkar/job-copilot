import { describe, expect, it } from "vitest";

import type { ServerStatus, Tool } from "./api";
import {
  enabledAfterToggle,
  formatPrice,
  integrationRows,
  toolLabel,
  toolsAtDefaults,
} from "./settings-model";

function makeStatus(overrides: Partial<ServerStatus> = {}): ServerStatus {
  return {
    ai_available: false,
    ai_configured: false,
    data_origin: "live",
    gmail_configured: false,
    model: "openai/gpt-4o-mini",
    offline_mode: false,
    session_token_budget: 200000,
    token_encryption_configured: false,
    tracing_enabled: false,
    web_search_available: false,
    web_search_configured: false,
    ...overrides,
  };
}

function makeTool(overrides: Partial<Tool> = {}): Tool {
  return {
    name: "read_posting",
    label: "📄 Read job postings",
    description: "Reads a posting you link.",
    available: true,
    enabled: true,
    default_enabled: true,
    needs_approval: false,
    ...overrides,
  };
}

function row(status: ServerStatus, id: string) {
  const found = integrationRows(status).find((candidate) => candidate.id === id);
  if (!found) throw new Error(`no row ${id}`);
  return found;
}

describe("integrationRows", () => {
  it("lists every integration once, in a fixed order", () => {
    expect(integrationRows(makeStatus()).map((r) => r.id)).toEqual([
      "ai",
      "web_search",
      "gmail",
      "token_encryption",
      "tracing",
    ]);
  });

  it("says 'Not configured' for everything on an empty server", () => {
    for (const r of integrationRows(makeStatus())) {
      expect(r.state).toBe("off");
      expect(["Not configured", "Off"]).toContain(r.stateLabel);
    }
  });

  it("separates configured-and-usable from configured-but-not-usable", () => {
    const status = makeStatus({
      ai_configured: true,
      ai_available: true,
      web_search_configured: true,
      web_search_available: false,
    });
    expect(row(status, "ai")).toMatchObject({ state: "ready", stateLabel: "Configured" });
    expect(row(status, "web_search")).toMatchObject({
      state: "limited",
      stateLabel: "Configured, not usable",
    });
  });

  it("offline mode: AI and search are built-in stand-ins, not the configured services", () => {
    const status = makeStatus({
      offline_mode: true,
      ai_available: true,
      web_search_available: true,
    });
    expect(row(status, "ai")).toMatchObject({ state: "limited", stateLabel: "Offline stand-in" });
    expect(row(status, "ai").note).toMatch(/nothing is sent out/);
    expect(row(status, "web_search").stateLabel).toBe("Offline stand-in");
  });

  it("Gmail links to its page and explains a missing Google sign-in", () => {
    const off = row(makeStatus(), "gmail");
    expect(off).toMatchObject({ state: "off", href: "/gmail" });
    expect(off.note).toMatch(/no Google sign-in set up/);
    expect(row(makeStatus({ gmail_configured: true }), "gmail")).toMatchObject({
      state: "ready",
      note: undefined,
    });
  });

  it("offline mode: Gmail is the sample mailbox, not a configured Google sign-in", () => {
    // The server reports gmail_configured=true offline, because the sample mailbox works.
    const gmail = row(makeStatus({ offline_mode: true, gmail_configured: true }), "gmail");
    expect(gmail).toMatchObject({ state: "limited", stateLabel: "Sample mailbox" });
    expect(gmail.note).toMatch(/Google is not contacted/);
  });

  it("tracing reads On or Off", () => {
    expect(row(makeStatus({ tracing_enabled: true }), "tracing").stateLabel).toBe("On");
    expect(row(makeStatus(), "tracing").stateLabel).toBe("Off");
  });
});

describe("tool switches", () => {
  it("drops a leading emoji from a tool's label", () => {
    expect(toolLabel("📄 Read job postings")).toBe("Read job postings");
    expect(toolLabel("Search the web")).toBe("Search the web");
  });

  it("saves the enabled tools after one switch, leaving unavailable ones out", () => {
    const tools = [
      makeTool({ name: "a" }),
      makeTool({ name: "b", enabled: false }),
      makeTool({ name: "c", available: false, enabled: true }),
    ];
    expect(enabledAfterToggle(tools, "b", true)).toEqual(["a", "b"]);
    expect(enabledAfterToggle(tools, "a", false)).toEqual([]);
  });

  it("knows when every available switch is at its default", () => {
    expect(toolsAtDefaults([makeTool(), makeTool({ available: false, enabled: false })])).toBe(
      true,
    );
    expect(toolsAtDefaults([makeTool({ enabled: false })])).toBe(false);
  });

  it("formats a price per million tokens, or a dash when unknown", () => {
    expect(formatPrice(0.15)).toBe("$0.15");
    expect(formatPrice(null)).toBe("–");
    expect(formatPrice(undefined)).toBe("–");
  });
});
