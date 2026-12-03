import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useQuery } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import { callsTo, renderSignedIn, serveApi, type FakeHandler } from "../board/testing";

import { fetchMemory, memoryKeys } from "./api";
import { RuleList } from "./RuleList";

type Rule = Schemas["StyleRuleOut"];

const LEARNED: Rule = {
  key: "r-learned",
  rule: "Avoid the word 'passionate'",
  source: "edit_diff",
  created_at: "2026-12-01T10:00:00Z",
  avoid_phrases: ["passionate"],
};
const RATED: Rule = {
  ...LEARNED,
  key: "r-rated",
  rule: "Keep paragraphs short",
  source: "rating",
  avoid_phrases: [],
};
const OWN: Rule = {
  ...LEARNED,
  key: "r-own",
  rule: "Always mention remote work",
  source: "explicit",
  avoid_phrases: [],
};

const UNDO = "/api/v1/insights/style-rules/{key}/undo";
const RULE = "/api/v1/insights/style-rules/{key}";
const RULES = "/api/v1/insights/style-rules";

function setup(routes: Record<string, FakeHandler> = {}, rules: Rule[] = [LEARNED, RATED, OWN]) {
  const calls = serveApi({
    "GET /api/v1/insights/memory": () => ({}),
    [`POST ${UNDO}`]: () => undefined,
    [`DELETE ${RULE}`]: () => undefined,
    [`PATCH ${RULE}`]: ({ body }) => ({ ...OWN, rule: (body as { text: string }).text }),
    [`POST ${RULES}`]: ({ body }) => ({
      ...OWN,
      key: "r-new",
      rule: (body as { text: string }).text,
    }),
    ...routes,
  });
  renderSignedIn(<WithMemoryQuery rules={rules} />);
  return calls;
}

/** Mounts the memory query as MemoryView does, so an invalidation re-reads it. */
function WithMemoryQuery({ rules }: { rules: Rule[] }) {
  useQuery({ queryKey: memoryKeys.memory, queryFn: ({ signal }) => fetchMemory(signal) });
  return <RuleList rules={rules} />;
}

/** Number of memory reads so far. */
function memoryReads(calls: ReturnType<typeof serveApi>): number {
  return callsTo(calls, "GET", "/api/v1/insights/memory").length;
}

describe("RuleList", () => {
  it("says where each rule came from and which words it bans", () => {
    setup();
    const items = screen.getAllByTestId("style-rule");
    expect(items[0]).toHaveTextContent("Learned from an edit you made to a draft");
    expect(items[0]).toHaveTextContent("drafts are checked for: “passionate”");
    expect(items[1]).toHaveTextContent("Learned from your ratings");
    expect(items[2]).toHaveTextContent("Added by you");
  });

  it("offers Undo for learned rules and Delete for the user's own", () => {
    setup();
    const [learned, rated, own] = screen.getAllByTestId("style-rule") as HTMLElement[];
    expect(
      within(learned!).getByRole("button", { name: /^Undo learned rule/ }),
    ).toBeInTheDocument();
    expect(
      within(learned!).queryByRole("button", { name: /^Delete rule/ }),
    ).not.toBeInTheDocument();
    expect(within(rated!).getByRole("button", { name: /^Undo learned rule/ })).toBeInTheDocument();
    expect(within(own!).getByRole("button", { name: /^Delete rule/ })).toBeInTheDocument();
    expect(within(own!).queryByRole("button", { name: /^Undo/ })).not.toBeInTheDocument();
  });

  it("undoes a learned rule with one click through the undo endpoint", async () => {
    const calls = setup();
    await waitFor(() => expect(memoryReads(calls)).toBe(1));
    await userEvent.click(
      screen.getByRole("button", { name: "Undo learned rule: Avoid the word 'passionate'" }),
    );

    await waitFor(() =>
      expect(screen.getByTestId("rule-status")).toHaveTextContent(
        "Undone. “Avoid the word 'passionate'” is forgotten and no longer applied.",
      ),
    );
    expect(callsTo(calls, "POST", UNDO)[0]?.params).toEqual({ path: { key: "r-learned" } });
    expect(callsTo(calls, "DELETE", RULE)).toHaveLength(0);
    // The list is read again from the server.
    await waitFor(() => expect(memoryReads(calls)).toBe(2));
  });

  it("shows why an undo failed and re-reads the rules", async () => {
    const calls = setup({
      [`POST ${UNDO}`]: () => {
        throw apiError(404, { code: "not_found", message: "That item no longer exists." });
      },
    });
    await waitFor(() => expect(memoryReads(calls)).toBe(1));
    await userEvent.click(screen.getByRole("button", { name: /^Undo learned rule: Avoid/ }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The rule was not undone");
    expect(alert).toHaveTextContent("That item no longer exists.");
    await waitFor(() => expect(memoryReads(calls)).toBe(2));
  });

  it("deletes the user's own rule only after confirmation", async () => {
    const calls = setup();
    await userEvent.click(
      screen.getByRole("button", { name: "Delete rule: Always mention remote work" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Delete this writing rule?" });
    expect(callsTo(calls, "DELETE", RULE)).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete rule" }));
    await waitFor(() =>
      expect(screen.getByTestId("rule-status")).toHaveTextContent("Rule deleted."),
    );
    expect(callsTo(calls, "DELETE", RULE)[0]?.params).toEqual({ path: { key: "r-own" } });
  });

  it("adds a rule, and shows the server's message under the input when it is refused", async () => {
    let refuse = true;
    const calls = setup({
      [`POST ${RULES}`]: ({ body }) => {
        if (refuse) {
          // The server names the stored field ("rule"), not the request's "text".
          throw apiError(422, {
            code: "invalid_input",
            message: "This rule looks like an instruction to the AI.",
            fields: { rule: "This rule looks like an instruction to the AI." },
          });
        }
        return { ...OWN, key: "r-new", rule: (body as { text: string }).text };
      },
    });
    const input = screen.getByRole("textbox", { name: /New writing rule/ });

    await userEvent.type(input, "abc");
    await userEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(screen.getByText("The rule is too short (at least 5 characters).")).toBeInTheDocument();
    expect(callsTo(calls, "POST", RULES)).toHaveLength(0);

    await userEvent.clear(input);
    await userEvent.type(input, "Never say synergy");
    await userEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(
      await screen.findByText("This rule looks like an instruction to the AI."),
    ).toBeInTheDocument();
    expect(input).toHaveValue("Never say synergy");

    refuse = false;
    await userEvent.click(screen.getByRole("button", { name: "Add rule" }));
    await waitFor(() => expect(screen.getByTestId("rule-status")).toHaveTextContent("Rule added."));
    expect(input).toHaveValue("");
    expect(callsTo(calls, "POST", RULES)[1]?.body).toEqual({ text: "Never say synergy" });
  });

  it("edits a rule in place", async () => {
    const calls = setup();
    await userEvent.click(
      screen.getByRole("button", { name: "Edit rule: Always mention remote work" }),
    );
    const input = screen.getByRole("textbox", { name: "Writing rule" });
    expect(input).toHaveFocus();
    await userEvent.clear(input);
    await userEvent.type(input, "Mention remote work once");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(callsTo(calls, "PATCH", RULE)[0]).toMatchObject({
        params: { path: { key: "r-own" } },
        body: { text: "Mention remote work once" },
      }),
    );
  });

  it("explains an empty list", () => {
    setup({}, []);
    expect(screen.getByTestId("no-rules")).toHaveTextContent("No writing rules yet");
  });
});
