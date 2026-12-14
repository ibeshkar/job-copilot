import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ChatMessage, CompanyCard, SalaryCard, ToolUse } from "./api";
import { followUps } from "./followUps";
import { MessageList } from "./MessageList";
import { callsTo, renderSignedIn, serveApi, THREAD_ID } from "./testing";
import { salaryBasis } from "./ToolCards";

const SALARY: SalaryCard = {
  kind: "salary",
  job_id: 4,
  role: "Senior Android Engineer",
  company: "Nordlicht Mobility",
  location: "Berlin",
  seniority: "senior",
  enough_data: true,
  low: 85_000,
  typical: 92_000,
  high: 100_000,
  currency: "EUR",
  period: "yearly",
  gross: true,
  pay_basis: "unknown",
  figures: 7,
  source_count: 4,
  from_posting: false,
  posting_salary: null,
  confidence: "medium",
  updated_at: "2026-12-12T09:00:00Z",
  sources: [
    { title: "<b>Pay</b> in Berlin", url: "https://pay.example.com/a", retrieved: "2026-12-12" },
    { title: "Bad", url: "javascript:alert(1)", retrieved: "2026-12-12" },
  ],
};

const COMPANY: CompanyCard = {
  kind: "company",
  name: "Nordlicht Mobility",
  domain: null,
  location: "Berlin",
  job_id: 4,
  facts: [
    {
      text: "They build route planning for couriers.",
      title: "About us",
      url: "https://about.example.com/",
      published: "2026-11-02",
    },
  ],
};

const tool = (name: string, card: SalaryCard | CompanyCard | null = null): ToolUse => ({
  name,
  label: name,
  args: {},
  result: "done",
  card,
});

const answer = (tools: ToolUse[], overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "answer-1",
  role: "assistant",
  text: "Ask the recruiter whether the range includes a bonus.",
  tools,
  ...overrides,
});

const QUESTION: ChatMessage = { id: "question-1", role: "user", text: "What salary?", tools: [] };

describe("salary and company cards", () => {
  it("the salary card shows the range, its basis and the sources, folded", async () => {
    const user = userEvent.setup();
    renderSignedIn(
      <MessageList messages={[QUESTION, answer([tool("estimate_salary", SALARY)])]} />,
    );
    const card = screen.getByTestId("salary-card");
    expect(card).toHaveAttribute("data-enough", "true");
    expect(within(card).getByText("Senior Android Engineer · Berlin")).toBeVisible();
    expect(within(card).getByTestId("salary-range")).toHaveTextContent("€85,000 – €100,000");
    expect(within(card).getByTestId("salary-basis")).toHaveTextContent(
      "Annual gross salary, EUR · based on 7 figures from 4 sources · updated 12 Dec",
    );
    expect(card).not.toHaveTextContent(/illustrative/i);
    await user.click(within(card).getByText("Sources (2)"));
    const link = within(card).getByRole("link", { name: /<b>Pay<\/b> in Berlin/ });
    expect(link).toHaveAttribute("href", "https://pay.example.com/a");
    expect(link).toHaveAttribute("target", "_blank");
    // A javascript: source is shown as its title, never as a link.
    expect(within(card).getAllByRole("link")).toHaveLength(1);
    expect(card.querySelector("b")).toBeNull();
  });

  it("with too little data the card says so and shows no range", () => {
    renderSignedIn(
      <MessageList
        messages={[
          answer([
            tool("estimate_salary", {
              ...SALARY,
              enough_data: false,
              low: null,
              typical: null,
              high: null,
              figures: 1,
            }),
          ]),
        ]}
      />,
    );
    const card = screen.getByTestId("salary-card");
    expect(card).toHaveAttribute("data-enough", "false");
    expect(within(card).getByText("Not enough salary data")).toBeVisible();
    expect(card).toHaveTextContent("Only 1 usable figure was found, so no range is shown.");
    expect(within(card).queryByTestId("salary-range")).toBeNull();
    expect(card).not.toHaveTextContent("€");
  });

  it("names the pay basis when the tool knows it", () => {
    expect(salaryBasis({ ...SALARY, pay_basis: "base", from_posting: true })).toBe(
      "Annual gross base salary, EUR · based on 7 figures from 4 sources (one is the posting's own) · updated 12 Dec",
    );
  });

  it("the company card shows logo, name and city, and facts with their source", () => {
    renderSignedIn(<MessageList messages={[answer([tool("research_company", COMPANY)])]} />);
    const card = screen.getByTestId("company-card");
    expect(within(card).getByText("Nordlicht Mobility · Berlin")).toBeVisible();
    expect(card).toHaveTextContent("They build route planning for couriers.");
    expect(within(card).getByRole("link", { name: /About us/ })).toHaveAttribute(
      "href",
      "https://about.example.com/",
    );
    expect(card).toHaveTextContent("2 Nov");
  });
});

describe("follow-ups", () => {
  it("come from templates keyed by the tools used, with another employer from the board", () => {
    expect(
      followUps([tool("estimate_salary", SALARY)], ["Nordlicht Mobility", "Kranich Logistik"]),
    ).toEqual([
      {
        label: "Compare with Kranich Logistik",
        prompt: "Compare this salary with Kranich Logistik.",
      },
      {
        label: "Draft a salary reply",
        prompt: "Draft a short reply to the recruiter about my salary expectations.",
      },
    ]);
    expect(followUps([tool("research_company", COMPANY)], []).map((f) => f.label)).toEqual([
      "What do they build?",
      "Prepare interview questions",
    ]);
    expect(followUps([tool("search_jobs")], []).map((f) => f.label)).toEqual([
      "Which fits me best?",
    ]);
    expect(followUps([], ["Kranich Logistik"])).toEqual([]);
    // Without another employer on the board, no "Compare with …".
    expect(followUps([tool("estimate_salary", SALARY)], ["Nordlicht Mobility"])).toHaveLength(1);
  });

  it("show under the newest answer only, and a click sends the prompt (no other request)", async () => {
    const user = userEvent.setup();
    const calls = serveApi({});
    const onFollowUp = vi.fn();
    renderSignedIn(
      <MessageList
        messages={[
          answer([tool("research_company", COMPANY)], { id: "old" }),
          QUESTION,
          answer([tool("research_company", COMPANY)], { id: "new" }),
        ]}
        threadId={THREAD_ID}
        onFollowUp={onFollowUp}
      />,
    );
    const groups = screen.getAllByRole("group", { name: "Follow-up questions" });
    expect(groups).toHaveLength(1);
    await user.click(
      within(groups[0] as HTMLElement).getByRole("button", { name: /What does Nordlicht/ }),
    );
    expect(onFollowUp).toHaveBeenCalledWith("What does Nordlicht Mobility build?");
    // Offering and picking a follow-up asks the chat API nothing (and no model).
    expect(calls.filter((call) => call.path.startsWith("/api/v1/chat"))).toEqual([]);
  });
});

describe("answer actions", () => {
  it("copies the answer, and the thumbs rate it with a pressed state", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const path = "/api/v1/chat/threads/{thread_id}/messages/{message_id}/feedback";
    const calls = serveApi({
      [`POST ${path}`]: (call) => ({
        message_id: "answer-1",
        rating: (call.body as { rating: string }).rating,
        note: (call.body as { note: string }).note,
        updated_at: "2026-12-14T10:00:00Z",
      }),
      [`DELETE ${path}`]: () => undefined,
      "GET /api/v1/chat/threads/{thread_id}": () => ({}),
    });
    renderSignedIn(<MessageList messages={[answer([])]} threadId={THREAD_ID} />);

    await user.click(screen.getByRole("button", { name: "Copy the answer" }));
    expect(writeText).toHaveBeenCalledWith("Ask the recruiter whether the range includes a bonus.");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeVisible();

    const up = screen.getByRole("button", { name: "Good answer" });
    expect(up).toHaveAttribute("aria-pressed", "false");
    await user.click(up);
    await waitFor(() => expect(callsTo(calls, "POST", path)).toHaveLength(1));
    expect(callsTo(calls, "POST", path)[0]?.params?.path).toEqual({
      thread_id: THREAD_ID,
      message_id: "answer-1",
    });
    expect(callsTo(calls, "POST", path)[0]?.body).toEqual({ rating: "up", note: "" });

    await user.click(screen.getByRole("button", { name: "Bad answer" }));
    const note = await screen.findByRole("textbox", { name: "What was wrong? (optional)" });
    await user.type(note, "Wrong city");
    await user.click(screen.getByRole("button", { name: "Save note" }));
    await waitFor(() => expect(callsTo(calls, "POST", path)).toHaveLength(3));
    expect(callsTo(calls, "POST", path)[2]?.body).toEqual({ rating: "down", note: "Wrong city" });
  });

  it("shows the saved rating as pressed, and clicking it again takes it back", async () => {
    const user = userEvent.setup();
    const path = "/api/v1/chat/threads/{thread_id}/messages/{message_id}/feedback";
    const calls = serveApi({
      [`DELETE ${path}`]: () => undefined,
      "GET /api/v1/chat/threads/{thread_id}": () => ({}),
    });
    const feedback = {
      message_id: "answer-1",
      rating: "up" as const,
      note: "",
      updated_at: "2026-12-14T10:00:00Z",
    };
    renderSignedIn(<MessageList messages={[answer([], { feedback })]} threadId={THREAD_ID} />);

    const up = screen.getByRole("button", { name: "Good answer" });
    expect(up).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Bad answer" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    await user.click(up);
    await waitFor(() => expect(callsTo(calls, "DELETE", path)).toHaveLength(1));
  });

  it("an answer without an id (or outside a chat) has no rating buttons", () => {
    renderSignedIn(<MessageList messages={[answer([], { id: "" })]} threadId={THREAD_ID} />);
    expect(screen.queryByTestId("answer-actions")).toBeNull();
  });
});
