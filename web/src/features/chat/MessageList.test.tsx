import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import type { ChatMessage } from "./api";
import { MessageList } from "./MessageList";

const HOSTILE =
  '<img src=x onerror="alert(1)"> **bold** [click](https://evil.example) https://evil.example/x';

const MESSAGES: ChatMessage[] = [
  { role: "user", text: "What does Lumen Health do?", tools: [] },
  {
    role: "assistant",
    text: "Lumen Health builds AI for clinics.\nSecond line.",
    tools: [
      {
        name: "research_company",
        label: "Research companies",
        args: { company: "Lumen Health", focus: "products" },
        result: `[1] Lumen Health builds AI for clinics. ${HOSTILE}`,
      },
    ],
  },
];

describe("MessageList", () => {
  it("shows the turns in order in a polite log, each named by its speaker", () => {
    renderWithProviders(<MessageList messages={MESSAGES} />);
    const log = screen.getByRole("log", { name: "Conversation" });
    expect(log).toHaveAttribute("aria-live", "polite");
    const turns = within(log).getAllByRole("article");
    expect(turns.map((turn) => turn.getAttribute("aria-label"))).toEqual([
      "You said",
      "Copilot answered",
    ]);
    expect(turns[0]).toHaveTextContent("What does Lumen Health do?");
    // Line breaks of the answer are kept as text (no Markdown rendering).
    expect(within(turns[1] as HTMLElement).getByText(/Second line\./).textContent).toBe(
      "Lumen Health builds AI for clinics.\nSecond line.",
    );
  });

  it("lists the tools of an answer with label, arguments and result", () => {
    renderWithProviders(<MessageList messages={MESSAGES} />);
    const tools = screen.getByRole("list", { name: "Tools used for this answer" });
    const tool = within(tools).getByRole("listitem");
    expect(tool).toHaveAttribute("data-tool", "research_company");
    expect(tool).toHaveAttribute("data-outcome", "done");
    expect(within(tool).getByText("Research companies")).toBeInTheDocument();
    expect(within(tool).getByText("Done")).toBeInTheDocument();
    expect(within(tool).getByText("company: Lumen Health · focus: products")).toBeInTheDocument();
    expect(tool).toHaveTextContent("[1] Lumen Health builds AI for clinics.");
  });

  it("renders tool results and answers as plain text: no HTML, no Markdown, no links", () => {
    const { container } = renderWithProviders(
      <MessageList
        messages={[...MESSAGES, { role: "assistant", text: `See ${HOSTILE}`, tools: [] }]}
      />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(container.querySelector("strong")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    // The hostile text is still there, as text.
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
    expect(container.textContent).toContain("[click](https://evil.example)");
  });

  it("shows a refused tool as a refusal with its reason, not as a result", () => {
    renderWithProviders(
      <MessageList
        messages={[
          { role: "user", text: "Read it", tools: [] },
          {
            role: "assistant",
            text: "That didn't work.",
            tools: [
              {
                name: "fetch_job_posting",
                label: "Read job postings",
                args: { url_or_text: "https://intranet.example/jobs?name=Ada+Example" },
                result:
                  "Tool error: I won't open that link: it contains personal details or free text (a name, an email address, a phone number or a long passage). Paste the link yourself if you want me to read it.",
              },
            ],
          },
        ]}
      />,
    );
    const tool = screen.getByTestId("tool-use");
    expect(tool).toHaveAttribute("data-outcome", "not_done");
    expect(within(tool).getByText("Not carried out")).toBeInTheDocument();
    const refusal = within(tool).getByTestId("tool-refusal");
    expect(refusal).toHaveTextContent("Why not:");
    expect(refusal).toHaveTextContent("I won't open that link: it contains personal details");
    expect(refusal).not.toHaveTextContent("Tool error:");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("says that a tool without a result is waiting for the user's decision", () => {
    renderWithProviders(
      <MessageList
        awaitingApproval
        messages={[
          { role: "user", text: "Move it", tools: [] },
          {
            role: "assistant",
            text: "",
            tools: [
              {
                name: "update_tracker",
                label: "Update my tracker",
                args: { job_id: 3 },
                result: "",
              },
            ],
          },
        ]}
      />,
    );
    expect(screen.getByTestId("tool-use")).toHaveAttribute("data-outcome", "waiting");
    expect(screen.getByText("Waiting for your decision")).toBeInTheDocument();
  });

  it("shows the message that was just sent until the thread includes it", () => {
    renderWithProviders(<MessageList messages={[]} pendingUserText="Hello there" />);
    const turn = screen.getByRole("article", { name: "You said" });
    expect(turn).toHaveAttribute("data-pending", "true");
    expect(turn).toHaveTextContent("Hello there");
  });
});
