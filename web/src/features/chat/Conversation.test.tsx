import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { DRAFT_PREFIX } from "@/hooks/useDraftAutosave";
import { IDEMPOTENCY_HEADER, type RunOut } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import type { ChatConfig, ChatTool, PendingApproval, Thread } from "./api";
import {
  BLOCKED_APPROVAL,
  BLOCKED_RUNNING,
  CHANGED_NOTICE,
  Conversation,
  NOT_WAITING_NOTICE,
  type OptimisticMessage,
} from "./Conversation";
import {
  callsTo,
  chatRun,
  makeApproval,
  makeThread,
  makeTool,
  MODEL_URL,
  renderSignedIn,
  serveApi,
  TEST_USER,
  THREAD_ID,
  trackerAction,
  urlAction,
  type FakeCall,
} from "./testing";

const CONFIG: ChatConfig = {
  starter_prompts: ["What should I apply to next?", "Summarise my applications this week"],
  min_chars: 2,
  max_chars: 4000,
};

const TOOLS: ChatTool[] = [
  makeTool({ name: "experience", label: "Search my experience" }),
  makeTool({ name: "tracker", label: "Read and update my tracker", needs_approval: true }),
  makeTool({ name: "salary", label: "Estimate salaries", available: false, enabled: false }),
  makeTool({ name: "company", label: "Research companies", enabled: false }),
];

const MESSAGES = "/api/v1/chat/threads/{thread_id}/messages";
const APPROVAL = "/api/v1/chat/threads/{thread_id}/approval";
const RETRY = "/api/v1/chat/threads/{thread_id}/retry";

interface World {
  thread: Thread;
  approval: PendingApproval | null;
  runs: Record<string, RunOut>;
  calls: FakeCall[];
}

/** A fake server for one chat. `routes` adds or replaces handlers. */
function serve(
  start: { thread?: Thread; approval?: PendingApproval | null } = {},
  routes: (world: World) => Record<string, (call: FakeCall) => unknown> = () => ({}),
): World {
  const approval = start.approval ?? null;
  const world: World = {
    thread: start.thread ?? makeThread({ pending_approval: approval }),
    approval,
    runs: {},
    calls: [],
  };
  if (world.thread.latest_run) world.runs[world.thread.latest_run.id] = world.thread.latest_run;
  world.calls = serveApi({
    "GET /api/v1/chat/config": () => CONFIG,
    "GET /api/v1/settings/tools": () => TOOLS,
    "GET /api/v1/chat/threads/{thread_id}": () => world.thread,
    [`GET ${APPROVAL}`]: () => ({ pending: world.approval }),
    "GET /api/v1/runs/{run_id}": (call) => {
      const run = world.runs[String(call.params?.path?.run_id)];
      if (!run) throw apiError(404);
      return run;
    },
    ...routes(world),
  });
  return world;
}

/** The server finishes a turn: the thread changes and names the finished run. */
function finishTurn(world: World, run: RunOut, changes: Partial<Thread>): RunOut {
  const finished: RunOut = { ...run, status: "succeeded" };
  world.runs[finished.id] = finished;
  world.approval = changes.pending_approval ?? null;
  world.thread = {
    ...world.thread,
    ...changes,
    pending_approval: world.approval,
    latest_run: finished,
  };
  return { ...run, status: "running" }; // what the start request answers
}

function Harness({
  threadId = THREAD_ID,
  onThreadCreated = vi.fn(),
}: {
  threadId?: string | null;
  onThreadCreated?: (id: string) => void;
}) {
  const [optimistic, setOptimistic] = useState<OptimisticMessage | null>(null);
  return (
    <Conversation
      threadId={threadId}
      onThreadCreated={onThreadCreated}
      optimistic={optimistic}
      onOptimisticChange={setOptimistic}
    />
  );
}

const box = () => screen.getByRole("textbox", { name: "Message to the copilot" });
const sendButton = () => screen.getByRole("button", { name: "Send" });

describe("Conversation: sending a message", () => {
  it("sends once with an idempotency key and the enabled tools, then shows the answer and refocuses the box", async () => {
    const user = userEvent.setup();
    const world = serve({}, (w) => ({
      [`POST ${MESSAGES}`]: () =>
        finishTurn(w, chatRun({ id: "run-2" }), {
          title: "What do my documents say about RAG?",
          messages: [
            { id: "msg-1", role: "user", text: "What do my documents say about RAG?", tools: [] },
            {
              id: "msg-2",
              role: "assistant",
              text: "Your CV mentions a RAG chatbot.",
              tools: [
                {
                  name: "search_my_experience",
                  label: "Search my experience",
                  args: { query: "RAG", k: 5 },
                  result: "[cv.md] (relevance 0.81) Built a RAG chatbot with LangChain.",
                },
              ],
            },
          ],
        }),
    }));
    renderSignedIn(<Harness />);
    await waitFor(() => expect(box()).toBeEnabled());

    await user.type(box(), "What do my documents say about RAG?{Enter}");

    const answer = await screen.findByRole("article", { name: "Copilot answered" });
    expect(answer).toHaveTextContent("Your CV mentions a RAG chatbot.");
    expect(within(answer).getByTestId("tool-use")).toHaveAttribute(
      "data-tool",
      "search_my_experience",
    );
    expect(screen.getAllByRole("article", { name: "You said" })).toHaveLength(1);

    const sent = callsTo(world.calls, "POST", MESSAGES);
    expect(sent).toHaveLength(1);
    expect(sent[0]?.params?.path).toEqual({ thread_id: THREAD_ID });
    expect(String(sent[0]?.params?.header?.[IDEMPOTENCY_HEADER])).toMatch(/^[0-9a-f-]{36}$/);
    // Only switches that are on AND usable on this server.
    expect(sent[0]?.body).toEqual({
      text: "What do my documents say about RAG?",
      tools: ["experience", "tracker"],
    });

    await waitFor(() => expect(box()).toBeEnabled());
    expect(box()).toHaveValue("");
    await waitFor(() => expect(box()).toHaveFocus());
  });

  it("keeps the text and shows the reason when the server refuses the message", async () => {
    const user = userEvent.setup();
    const world = serve({}, () => ({
      [`POST ${MESSAGES}`]: () => {
        throw apiError(422, {
          code: "invalid_input",
          message: "Some of the details aren't valid.",
          fields: { text: "Please write a little more." },
        });
      },
    }));
    renderSignedIn(<Harness />);
    await waitFor(() => expect(box()).toBeEnabled());

    await user.type(box(), "x{Enter}");

    expect(await screen.findByText("Please write a little more.")).toBeInTheDocument();
    expect(box()).toHaveValue("x");
    expect(callsTo(world.calls, "GET", "/api/v1/runs/{run_id}")).toHaveLength(0);
  });

  it("explains a server without a model as an error beside the composer", async () => {
    const user = userEvent.setup();
    serve({}, () => ({
      [`POST ${MESSAGES}`]: () => {
        throw apiError(503, {
          code: "configuration_error",
          message: "Offline mode has no AI model for this feature.",
          retryable: false,
        });
      },
    }));
    renderSignedIn(<Harness />);
    await waitFor(() => expect(box()).toBeEnabled());
    await user.type(box(), "Hello there{Enter}");

    // The shared start hook repeats a 503 twice (about 3 s) before it reports the error.
    const alert = await screen.findByRole("alert", {}, { timeout: 6000 });
    expect(alert).toHaveTextContent("Your message wasn't sent");
    expect(alert).toHaveTextContent("Offline mode has no AI model for this feature.");
    expect(box()).toHaveValue("Hello there");
  }, 10_000);

  it("creates the chat with the first message of a new conversation", async () => {
    const user = userEvent.setup();
    const onThreadCreated = vi.fn();
    const world = serve({}, (w) => ({
      "POST /api/v1/chat/threads": () => ({ id: THREAD_ID, title: "New chat", updated_at: null }),
      [`POST ${MESSAGES}`]: () => finishTurn(w, chatRun({ id: "run-3" }), {}),
    }));
    renderSignedIn(<Harness threadId={null} onThreadCreated={onThreadCreated} />);
    expect(screen.getByRole("heading", { name: "Ask the copilot" })).toBeInTheDocument();

    await user.type(box(), "Hello there");
    await user.click(sendButton());

    await waitFor(() => expect(onThreadCreated).toHaveBeenCalledExactlyOnceWith(THREAD_ID));
    expect(callsTo(world.calls, "POST", "/api/v1/chat/threads")).toHaveLength(1);
    expect(callsTo(world.calls, "POST", MESSAGES)[0]?.params?.path).toEqual({
      thread_id: THREAD_ID,
    });
    // The run is remembered for the new chat's subject, so its page follows it.
    expect(window.sessionStorage.getItem(`jc:run:chat:${THREAD_ID}`)).toBe("run-3");
  });

  it("returns focus to the box after the first turn of a new chat, which opens under its id", async () => {
    const user = userEvent.setup();
    serve({}, (w) => ({
      "POST /api/v1/chat/threads": () => ({ id: THREAD_ID, title: "New chat", updated_at: null }),
      [`POST ${MESSAGES}`]: () =>
        finishTurn(w, chatRun({ id: "run-new" }), {
          messages: [
            { id: "msg-3", role: "user", text: "Hello there", tools: [] },
            { id: "msg-4", role: "assistant", text: "Hello! How can I help?", tools: [] },
          ],
        }),
    }));
    // Like ChatView: the created chat is opened under its id, so the conversation mounts anew.
    function NewChat() {
      const [threadId, setThreadId] = useState<string | null>(null);
      const [optimistic, setOptimistic] = useState<OptimisticMessage | null>(null);
      return (
        <Conversation
          key={threadId ?? "new"}
          threadId={threadId}
          onThreadCreated={setThreadId}
          optimistic={optimistic}
          onOptimisticChange={setOptimistic}
        />
      );
    }
    renderSignedIn(<NewChat />);

    await user.type(box(), "Hello there");
    await user.keyboard("{Enter}");

    expect(await screen.findByText("Hello! How can I help?")).toBeInTheDocument();
    await waitFor(() => expect(box()).toHaveFocus());
    expect(screen.getAllByText("Hello there")).toHaveLength(1); // no leftover optimistic copy
  });

  it("puts an example prompt into the box without sending it", async () => {
    const user = userEvent.setup();
    const world = serve();
    renderSignedIn(<Harness />);

    await user.click(
      await screen.findByRole("button", { name: "Use the example: What should I apply to next?" }),
    );

    expect(box()).toHaveValue("What should I apply to next?");
    expect(box()).toHaveFocus();
    expect(callsTo(world.calls, "POST", MESSAGES)).toHaveLength(0);
  });

  it("restores unsent text after a reload", async () => {
    window.localStorage.setItem(
      `${DRAFT_PREFIX}u${TEST_USER.id}:chat:${THREAD_ID}:r0`,
      JSON.stringify({ savedAt: "2026-01-05T09:00:00.000Z", value: "half a thought" }),
    );
    serve();
    renderSignedIn(<Harness />);
    await waitFor(() => expect(box()).toHaveValue("half a thought"));
  });
});

describe("Conversation: gating the composer", () => {
  it("is disabled with the reason while a run is active, and shows that run's progress", async () => {
    const running = chatRun({
      id: "run-active",
      status: "running",
      progress: ["Thinking…", "Using Search my experience…"],
    });
    const world = serve({
      thread: makeThread({
        messages: [{ id: "msg-5", role: "user", text: "What do my documents say?", tools: [] }],
        latest_run: running,
      }),
    });
    renderSignedIn(<Harness />);

    const progress = await screen.findByRole("region", { name: "Answering your message" });
    expect(progress).toHaveAttribute("data-run-id", "run-active");
    expect(progress).toHaveTextContent("In progress: Using Search my experience");
    expect(box()).toBeDisabled();
    expect(box()).toHaveAccessibleDescription(BLOCKED_RUNNING);
    expect(sendButton()).toBeDisabled();
    // Reopening the page resumes the run; nothing is sent again.
    expect(callsTo(world.calls, "POST", MESSAGES)).toHaveLength(0);
  });

  it("is disabled with the reason while an approval card is open", async () => {
    const approval = makeApproval([trackerAction()]);
    const world = serve({ approval });
    renderSignedIn(<Harness />);

    expect(
      await screen.findByRole("region", { name: "The copilot wants to change your board" }),
    ).toBeInTheDocument();
    expect(box()).toBeDisabled();
    expect(box()).toHaveAccessibleDescription(BLOCKED_APPROVAL);
    expect(sendButton()).toBeDisabled();
    expect(callsTo(world.calls, "GET", APPROVAL).length).toBeGreaterThan(0);
  });
});

describe("Conversation: deciding an approval", () => {
  it("sends only the approval id and the decision, then shows the outcome", async () => {
    const user = userEvent.setup();
    const approval = makeApproval([urlAction()]);
    const world = serve({ approval }, (w) => ({
      [`POST ${APPROVAL}`]: () =>
        finishTurn(w, chatRun({ id: "run-approve", kind: "chat_approval" }), {
          messages: [
            { id: "msg-6", role: "user", text: "Find me a posting", tools: [] },
            { id: "msg-7", role: "assistant", text: "It is a Junior AI Engineer role.", tools: [] },
          ],
          pending_approval: null,
        }),
    }));
    renderSignedIn(<Harness />);
    const card = await screen.findByTestId("approval-card");
    expect(within(card).getByTestId("approval-url").textContent).toBe(MODEL_URL);

    await user.click(within(card).getByRole("button", { name: "Approve and open this link" }));

    expect(await screen.findByText("It is a Junior AI Engineer role.")).toBeInTheDocument();
    const decisions = callsTo(world.calls, "POST", APPROVAL);
    expect(decisions).toHaveLength(1);
    expect(decisions[0]?.body).toEqual({ approval_id: approval.approval_id, decision: "approve" });
    expect(JSON.stringify(decisions[0]?.body)).not.toContain("http");
    expect(String(decisions[0]?.params?.header?.[IDEMPOTENCY_HEADER])).toMatch(/^[0-9a-f-]{36}$/);

    await waitFor(() => expect(screen.queryByTestId("approval-card")).toBeNull());
    await waitFor(() => expect(box()).toBeEnabled());
    await waitFor(() => expect(box()).toHaveFocus());
  });

  it("sends reject for Decline", async () => {
    const user = userEvent.setup();
    const approval = makeApproval([trackerAction()]);
    const world = serve({ approval }, (w) => ({
      "GET /api/v1/jobs/{job_id}": () => {
        throw apiError(404);
      },
      [`POST ${APPROVAL}`]: () =>
        finishTurn(w, chatRun({ id: "run-reject", kind: "chat_approval" }), {
          messages: [
            {
              id: "msg-8",
              role: "assistant",
              text: "Okay, I haven't changed anything on your board.",
              tools: [],
            },
          ],
          pending_approval: null,
        }),
    }));
    renderSignedIn(<Harness />);

    await user.click(await screen.findByRole("button", { name: "Decline" }));

    expect(
      await screen.findByText("Okay, I haven't changed anything on your board."),
    ).toBeInTheDocument();
    expect(callsTo(world.calls, "POST", APPROVAL)[0]?.body).toEqual({
      approval_id: approval.approval_id,
      decision: "reject",
    });
  });

  it("CHANGED: approves nothing, reads the state again and shows what is waiting now", async () => {
    const user = userEvent.setup();
    const first = makeApproval([urlAction()], "apr-00000000000000000000000a");
    const otherUrl = "https://other.example.org/careers/7";
    const second = makeApproval(
      [urlAction({ id: "call_9", url: otherUrl, summary: `Open this link: ${otherUrl}` })],
      "apr-00000000000000000000000b",
    );
    const world = serve({ approval: first }, (w) => ({
      [`POST ${APPROVAL}`]: () => {
        w.approval = second;
        w.thread = { ...w.thread, pending_approval: second };
        throw apiError(409, {
          code: "approval_changed",
          message: "The request waiting for your approval has changed.",
        });
      },
    }));
    renderSignedIn(<Harness />);
    const card = await screen.findByTestId("approval-card");

    await user.click(within(card).getByRole("button", { name: "Approve and open this link" }));

    expect(await screen.findByTestId("approval-changed")).toHaveTextContent(CHANGED_NOTICE);
    await waitFor(() => expect(screen.getByTestId("approval-url").textContent).toBe(otherUrl));
    expect(screen.getByTestId("approval-card")).toHaveAttribute(
      "data-approval-id",
      second.approval_id,
    );
    // No run was started, and the buttons work again for the new request.
    expect(callsTo(world.calls, "GET", "/api/v1/runs/{run_id}")).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Approve and open this link" })).toBeEnabled();
    expect(box()).toBeDisabled();
  });

  it("NOT_WAITING: reads the state again and says that nothing is waiting", async () => {
    const user = userEvent.setup();
    const approval = makeApproval([urlAction()]);
    const world = serve({ approval }, (w) => ({
      [`POST ${APPROVAL}`]: () => {
        w.approval = null;
        w.thread = { ...w.thread, pending_approval: null };
        throw apiError(409, {
          code: "not_waiting",
          message: "There is no action waiting for your approval.",
        });
      },
    }));
    renderSignedIn(<Harness />);

    await user.click(await screen.findByRole("button", { name: "Decline" }));

    expect(await screen.findByTestId("approval-not-waiting")).toHaveTextContent(NOT_WAITING_NOTICE);
    await waitFor(() => expect(screen.queryByTestId("approval-card")).toBeNull());
    await waitFor(() => expect(box()).toBeEnabled());
    expect(callsTo(world.calls, "GET", "/api/v1/runs/{run_id}")).toHaveLength(0);
  });

  it("PENDING: a message refused because a card opened elsewhere shows that card", async () => {
    const user = userEvent.setup();
    const approval = makeApproval([trackerAction()]);
    serve({}, (w) => ({
      "GET /api/v1/jobs/{job_id}": () => {
        throw apiError(404);
      },
      [`POST ${MESSAGES}`]: () => {
        w.approval = approval;
        w.thread = { ...w.thread, pending_approval: approval };
        throw apiError(409, {
          code: "approval_pending",
          message: "Please approve or decline the request above before you send a new message.",
        });
      },
    }));
    renderSignedIn(<Harness />);
    await waitFor(() => expect(box()).toBeEnabled());

    await user.type(box(), "Never mind{Enter}");

    expect(await screen.findByTestId("approval-card")).toBeInTheDocument();
    expect(screen.getByText("Your message wasn't sent")).toBeInTheDocument();
    expect(box()).toHaveValue("Never mind");
    expect(box()).toHaveAccessibleDescription(BLOCKED_APPROVAL);
  });
});

describe("Conversation: a turn that failed", () => {
  const failed = chatRun({
    id: "run-failed",
    status: "failed",
    progress: ["Thinking…", "Used Search my experience", "Thinking…"],
    error_code: "budget_exceeded",
    error_message: "This answer reached its limit of model calls.",
    retryable: true,
  });

  it("explains the failure from its code and message and continues only when the API allows it", async () => {
    const user = userEvent.setup();
    const world = serve(
      {
        thread: makeThread({
          messages: [{ id: "msg-9", role: "user", text: "Compare all my jobs", tools: [] }],
          can_retry: true,
          latest_run: failed,
        }),
      },
      (w) => ({
        [`POST ${RETRY}`]: () =>
          finishTurn(w, chatRun({ id: "run-retry", kind: "chat_retry" }), {
            can_retry: false,
            messages: [
              { id: "msg-10", role: "user", text: "Compare all my jobs", tools: [] },
              { id: "msg-11", role: "assistant", text: "Here is the comparison.", tools: [] },
            ],
          }),
      }),
    );
    renderSignedIn(<Harness />);

    const progress = await screen.findByRole("region", { name: "Answering your message" });
    expect(progress).toHaveAttribute("data-run-status", "failed");
    expect(progress).toHaveTextContent("This answer reached its limit of model calls.");
    expect(progress).toHaveTextContent("Done: Used Search my experience"); // finished steps stay
    const help = within(progress).getByTestId("turn-failure");
    expect(help).toHaveAttribute("data-error-code", "budget_exceeded");
    expect(help).toHaveTextContent("reached the limit for one answer");
    expect(help).toHaveTextContent("Your message and every finished step are saved.");
    expect(box()).toBeEnabled(); // a new message is still possible

    await user.click(within(help).getByRole("button", { name: "Continue the answer" }));

    expect(await screen.findByText("Here is the comparison.")).toBeInTheDocument();
    expect(callsTo(world.calls, "POST", RETRY)).toHaveLength(1);
    expect(callsTo(world.calls, "POST", MESSAGES)).toHaveLength(0); // the message is not re-sent
    await waitFor(() => expect(screen.queryByTestId("turn-failure")).toBeNull());
  });

  it("a budget stop as the API reports it today (generic code, the limit in the message) offers Continue", async () => {
    // app/services/chat_api.py turns the chat's one "error" event into a typed error by its
    // text; the budget message names the limit, so the run's code is "action_failed".
    const message =
      "This action reached its limit of 4 AI requests and was stopped before spending more. " +
      "Everything finished so far is saved. Continue to pick up from the last saved step.";
    serve({
      thread: makeThread({
        messages: [{ id: "msg-12", role: "user", text: "What salary should I ask?", tools: [] }],
        can_retry: true,
        latest_run: { ...failed, error_code: "action_failed", error_message: message },
      }),
    });
    renderSignedIn(<Harness />);

    const progress = await screen.findByRole("region", { name: "Answering your message" });
    expect(progress).toHaveTextContent("reached its limit of 4 AI requests");
    const help = within(progress).getByTestId("turn-failure");
    expect(help).toHaveTextContent("Your message and every finished step are saved.");
    expect(within(help).getByRole("button", { name: "Continue the answer" })).toBeEnabled();
    expect(box()).toBeEnabled();
  });

  it("offers no retry when the API says the answer cannot continue", async () => {
    serve({
      thread: makeThread({
        messages: [{ id: "msg-13", role: "user", text: "Compare all my jobs", tools: [] }],
        can_retry: false,
        latest_run: {
          ...failed,
          error_code: "ai_service_unavailable",
          error_message: "The AI service is busy, please retry.",
        },
      }),
    });
    renderSignedIn(<Harness />);

    const help = await screen.findByTestId("turn-failure");
    expect(help).toHaveTextContent("The AI service did not answer.");
    expect(help).toHaveTextContent("Wait a moment and send the message again.");
    expect(screen.queryByRole("button", { name: "Continue the answer" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});

describe("Conversation: a chat that is gone", () => {
  it("says so and offers a new chat", async () => {
    serveApi({
      "GET /api/v1/chat/config": () => CONFIG,
      "GET /api/v1/settings/tools": () => TOOLS,
    });
    renderSignedIn(<Harness />);
    expect(
      await screen.findByRole("heading", { name: "This chat doesn't exist any more" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start a new chat" })).toHaveAttribute("href", "/chat");
  });
});
