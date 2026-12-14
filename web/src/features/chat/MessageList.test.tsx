import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import type { ChatMessage } from "./api";
import { MessageList } from "./MessageList";

const HOSTILE =
  '<img src=x onerror="alert(1)"> **bold** [click](https://evil.example) https://evil.example/x';

const MESSAGES: ChatMessage[] = [
  { id: "msg-1", role: "user", text: "What does Lumen Health do?", tools: [] },
  {
    id: "msg-2",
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
    // The answer's own line break is kept (one paragraph, a <br> between the lines).
    const paragraph = within(turns[1] as HTMLElement).getByText(/Second line\./);
    expect(paragraph.tagName).toBe("P");
    expect(paragraph.querySelectorAll("br")).toHaveLength(1);
    expect(paragraph.textContent).toBe("Lumen Health builds AI for clinics.Second line.");
  });

  it("names the tools on one quiet line that opens to the details", () => {
    renderWithProviders(
      <MessageList
        messages={[
          { id: "msg-8", role: "user", text: "What should I ask for?", tools: [] },
          {
            id: "msg-9",
            role: "assistant",
            text: "Ask for 70,000.",
            tools: [
              {
                name: "get_applications",
                label: "🗂️ Read and update my tracker",
                args: {},
                result: "3 cards",
              },
              {
                name: "estimate_salary",
                label: "💰 Estimate salaries",
                args: { job_id: 6, refresh: false, city: "Berlin" },
                result: "62,000 – 78,000 EUR",
              },
            ],
          },
        ]}
      />,
    );
    const uses = screen.getByTestId("tool-uses");
    expect(uses.tagName).toBe("DETAILS");
    expect(uses).not.toHaveAttribute("open");
    const line = uses.querySelector("summary") as HTMLElement;
    expect(line).toHaveTextContent(/^Used: application tracker, salary estimate/);
    // Tabler icons, never the server's emoji; no raw ids or switches in the details.
    expect(uses.querySelectorAll("svg.tabler-icon").length).toBeGreaterThanOrEqual(3);
    expect(uses.textContent).not.toMatch(/[\u{1F300}-\u{1FAFF}]/u);
    expect(uses).toHaveTextContent("Estimate salaries");
    expect(uses).toHaveTextContent("city: Berlin");
    expect(uses).not.toHaveTextContent("job id");
    expect(uses).not.toHaveTextContent("refresh");
    expect(screen.queryByText(/Tools used/)).toBeNull();
  });

  it("lists the tools of an answer with label, arguments and result", () => {
    renderWithProviders(<MessageList messages={MESSAGES} />);
    expect(screen.getByTestId("tool-uses").querySelector("summary")).toHaveTextContent(
      /^Used: company research/,
    );
    const tools = screen.getByRole("list", { name: "Tools used for this answer" });
    const tool = within(tools).getByRole("listitem");
    expect(tool).toHaveAttribute("data-tool", "research_company");
    expect(tool).toHaveAttribute("data-outcome", "done");
    expect(within(tool).getByText("Research companies")).toBeInTheDocument();
    expect(within(tool).getByText("Done")).toBeInTheDocument();
    expect(within(tool).getByText("company: Lumen Health · focus: products")).toBeInTheDocument();
    expect(tool).toHaveTextContent("[1] Lumen Health builds AI for clinics.");
  });

  it("renders tool results as plain text and answers as safe Markdown: never HTML", () => {
    const { container } = renderWithProviders(
      <MessageList
        messages={[
          ...MESSAGES,
          { id: "msg-3", role: "assistant", text: `See ${HOSTILE}`, tools: [] },
        ]}
      />,
    );
    expect(container.querySelector("img")).toBeNull();
    // Tool results: no Markdown, no links at all.
    const tool = screen.getByTestId("tool-use");
    expect(tool.querySelector("a, strong")).toBeNull();
    expect(tool).toHaveTextContent("**bold** [click](https://evil.example)");
    // The answer: the Markdown subset only. Its links are the http(s) one it wrote and the
    // bare address, labelled with its site name; both in a new tab without an opener.
    const answer = screen.getAllByTestId("turn-assistant")[1] as HTMLElement;
    expect(answer.querySelector("strong")).toHaveTextContent("bold");
    const links = within(answer).getAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "https://evil.example/");
    expect(links[1]).toHaveAttribute("href", "https://evil.example/x");
    expect(links[1]).toHaveTextContent(/^evil\.example/);
    for (const link of links) expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(answer).not.toHaveTextContent("https://evil.example/x");
    // The hostile text is still there, as text.
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
    expect(container.textContent).toContain("[click](https://evil.example)");
  });

  it("shows a refused tool as a refusal with its reason, not as a result", () => {
    renderWithProviders(
      <MessageList
        messages={[
          { id: "msg-4", role: "user", text: "Read it", tools: [] },
          {
            id: "msg-5",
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
    // The details start open, so the reason is in view; the line says it too.
    expect(screen.getByTestId("tool-uses")).toHaveAttribute("open");
    expect(screen.getByTestId("tool-uses").querySelector("summary")).toHaveTextContent(
      "Used: job posting reader · 1 not carried out",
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
          { id: "msg-6", role: "user", text: "Move it", tools: [] },
          {
            id: "msg-7",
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
