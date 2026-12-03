import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { draftKey } from "@/hooks";
import { apiError } from "@/test/fixtures";

import { callsTo, renderSignedIn, serveApi, TEST_USER, type FakeHandler } from "../board/testing";

import { DeleteAllData } from "./DeleteAllData";
import {
  actionLabel,
  DELETE_CONFIRM_WORD,
  DELETED_WITH_ALL_DATA,
  formatCost,
  formatLatency,
  isLearnedRule,
  periodSince,
  textProblem,
} from "./memory-model";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const DELETE_ALL = "/api/v1/insights/delete-all";

function setup(routes: Record<string, FakeHandler> = {}) {
  const calls = serveApi({
    [`POST ${DELETE_ALL}`]: () => ({
      deleted: true,
      message: "Everything stored about you was deleted.",
    }),
    ...routes,
  });
  renderSignedIn(<DeleteAllData />);
  return calls;
}

async function openDialog(): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("button", { name: "Delete all my data" }));
  return screen.findByRole("dialog", { name: "Delete all your data?" });
}

beforeEach(() => router.push.mockClear());

describe("DeleteAllData", () => {
  it("lists exactly what is removed and what stays before anything is asked", () => {
    setup();
    for (const item of DELETED_WITH_ALL_DATA) expect(screen.getByText(item)).toBeInTheDocument();
    expect(screen.getByText(/Your account stays/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the confirm button disabled until the word DELETE is typed", async () => {
    const calls = setup();
    const dialog = await openDialog();
    const confirm = within(dialog).getByRole("button", { name: "Delete everything" });
    const input = within(dialog).getByRole("textbox", { name: "Type DELETE to confirm" });
    expect(confirm).toBeDisabled();

    await userEvent.type(input, "delete");
    expect(confirm).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "DELET");
    expect(confirm).toBeDisabled();
    await userEvent.type(input, "E");
    expect(confirm).toBeEnabled();
    expect(callsTo(calls, "POST", DELETE_ALL)).toHaveLength(0);
  });

  it("cancelling sends nothing", async () => {
    const calls = setup();
    const dialog = await openDialog();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(callsTo(calls, "POST", DELETE_ALL)).toHaveLength(0);
  });

  it("sends the confirmation word, forgets local drafts and goes to the first-run page", async () => {
    const key = draftKey({ userId: TEST_USER.id, resource: "job:1:notes", revision: 1 });
    window.localStorage.setItem(
      key,
      JSON.stringify({ savedAt: "2026-12-01T10:00:00Z", value: "x" }),
    );
    const calls = setup();
    const dialog = await openDialog();
    await userEvent.type(within(dialog).getByRole("textbox"), "DELETE");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete everything" }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/welcome"));
    expect(callsTo(calls, "POST", DELETE_ALL)[0]?.body).toEqual({ confirm: DELETE_CONFIRM_WORD });
    expect(window.localStorage.getItem(key)).toBeNull();
  });

  it("shows a failure inside the dialog and stays on the page", async () => {
    setup({
      [`POST ${DELETE_ALL}`]: () => {
        throw apiError(500, {
          code: "internal_error",
          message: "Something went wrong. Please try again.",
        });
      },
    });
    const dialog = await openDialog();
    await userEvent.type(within(dialog).getByRole("textbox"), "DELETE");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete everything" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Something went wrong");
    expect(router.push).not.toHaveBeenCalled();
  });
});

describe("memory-model", () => {
  it("tells learned rules from the user's own", () => {
    expect(isLearnedRule({ source: "edit_diff" })).toBe(true);
    expect(isLearnedRule({ source: "rating" })).toBe(true);
    expect(isLearnedRule({ source: "explicit" })).toBe(false);
  });

  it("checks a text against its limits", () => {
    const limits = { min: 5, max: 10 };
    expect(textProblem("  ", limits, "fact")).toBe("Enter the fact.");
    expect(textProblem("abc", limits, "fact")).toMatch(/too short/);
    expect(textProblem("x".repeat(11), limits, "fact")).toMatch(/too long/);
    expect(textProblem("Speaks Czech", { min: 5, max: 500 }, "fact")).toBeNull();
  });

  it("formats usage numbers", () => {
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0062)).toBe("$0.0062");
    expect(formatCost(12.5)).toBe("$12.50");
    expect(formatLatency(null)).toBe("–");
    expect(formatLatency(840)).toBe("840 ms");
    expect(formatLatency(2340)).toBe("2.3 s");
    expect(actionLabel("analyse_fit")).toBe("Analyse fit");
  });

  it("turns a period into the start of its first day", () => {
    const now = new Date(2026, 11, 2, 15, 30);
    expect(periodSince("all", now)).toBeNull();
    expect(periodSince("today", now)).toBe(new Date(2026, 11, 2).toISOString());
    expect(periodSince("7", now)).toBe(new Date(2026, 10, 25).toISOString());
  });
});
