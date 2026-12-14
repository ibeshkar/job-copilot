import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { ChatView } from "./ChatView";
import { callsTo, makeThread, renderSignedIn, serveApi, THREAD_ID } from "./testing";

const navigation = vi.hoisted(() => ({
  replace: vi.fn(),
  search: new URLSearchParams(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navigation.replace, push: vi.fn() }),
  useSearchParams: () => navigation.search,
}));

const OTHER_ID = "chat-ffffffffffff";

function onboarding(overrides: Record<string, unknown> = {}) {
  return {
    is_ready: false,
    has_profile: false,
    has_documents: false,
    has_preferences: false,
    document_count: 0,
    chunk_count: 0,
    demo_available: true,
    message: "",
    next_step: "profile",
    steps: [],
    ...overrides,
  };
}

function serve(setup: Record<string, unknown> | null = null) {
  let threads = [
    {
      id: THREAD_ID,
      title: "Summarise my applications this week",
      updated_at: "2026-01-06T10:00:00Z",
    },
    { id: OTHER_ID, title: "New chat", updated_at: "2026-01-05T09:00:00Z" },
  ];
  return serveApi({
    "GET /api/v1/chat/config": () => ({ starter_prompts: [], min_chars: 2, max_chars: 4000 }),
    "GET /api/v1/settings/tools": () => [],
    "GET /api/v1/chat/threads": () => threads,
    "GET /api/v1/profile/onboarding": () => {
      if (setup === null) throw apiError(404);
      return setup;
    },
    "GET /api/v1/chat/threads/{thread_id}": (call) => {
      const id = String(call.params?.path?.thread_id);
      const found = threads.find((thread) => thread.id === id);
      if (!found) throw apiError(404);
      return makeThread({ ...found });
    },
    "GET /api/v1/chat/threads/{thread_id}/approval": () => ({ pending: null }),
    "DELETE /api/v1/chat/threads/{thread_id}": (call) => {
      threads = threads.filter((thread) => thread.id !== call.params?.path?.thread_id);
      return undefined;
    },
  });
}

describe("ChatView", () => {
  beforeEach(() => {
    navigation.replace.mockReset();
    navigation.search = new URLSearchParams();
  });

  it("lists the chats newest first as links and marks the open one", async () => {
    navigation.search = new URLSearchParams({ thread: THREAD_ID });
    serve();
    renderSignedIn(<ChatView />);

    expect(screen.getByRole("heading", { level: 1, name: "Copilot Chat" })).toBeInTheDocument();
    const list = await screen.findByRole("navigation", { name: "Chats" });
    await within(list).findByRole("link", { name: /Summarise my applications/ });
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      `/chat?thread=${THREAD_ID}`,
      `/chat?thread=${OTHER_ID}`,
    ]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[1]).not.toHaveAttribute("aria-current");
    // "New chat" is the header's primary action now, and the list is titled Recent chats.
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute("href", "/chat");
    expect(screen.getByRole("heading", { level: 2, name: "Recent chats" })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "Summarise my applications this week" }),
    ).toBeInTheDocument();
  });

  it("deletes a chat only after confirmation and leaves a deleted open chat", async () => {
    const user = userEvent.setup();
    navigation.search = new URLSearchParams({ thread: THREAD_ID });
    const calls = serve();
    renderSignedIn(<ChatView />);

    await user.click(
      await screen.findByRole("button", {
        name: "Delete chat “Summarise my applications this week”",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Delete this chat?" });
    expect(dialog).toHaveTextContent("all its messages will be removed");
    expect(callsTo(calls, "DELETE", "/api/v1/chat/threads/{thread_id}")).toHaveLength(0);
    const readsBefore = callsTo(calls, "GET", "/api/v1/chat/threads/{thread_id}").length;

    await user.click(within(dialog).getByRole("button", { name: "Delete chat" }));

    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/chat"));
    const deleted = callsTo(calls, "DELETE", "/api/v1/chat/threads/{thread_id}");
    expect(deleted).toHaveLength(1);
    expect(deleted[0]?.params?.path).toEqual({ thread_id: THREAD_ID });
    await waitFor(() =>
      expect(
        screen.queryByRole("link", { name: /Summarise my applications this week/ }),
      ).toBeNull(),
    );
    // The deleted chat is not read again while it is still on screen (that would be a 404).
    expect(callsTo(calls, "GET", "/api/v1/chat/threads/{thread_id}")).toHaveLength(readsBefore);
  });

  it("keeps the chat when the confirmation is cancelled", async () => {
    const user = userEvent.setup();
    const calls = serve();
    renderSignedIn(<ChatView />);

    await user.click(await screen.findByRole("button", { name: "Delete chat “New chat”" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete this chat?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsTo(calls, "DELETE", "/api/v1/chat/threads/{thread_id}")).toHaveLength(0);
  });

  it("opens a new conversation when no chat is named in the address", async () => {
    serve();
    renderSignedIn(<ChatView />);
    expect(await screen.findByRole("heading", { level: 2, name: "New chat" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Message to the copilot" })).toBeEnabled();
  });

  it("before setup, says the copilot doesn't know the user yet and links to the setup", async () => {
    serve(onboarding());
    renderSignedIn(<ChatView />);
    const notice = await screen.findByTestId("chat-setup-notice");
    expect(notice).toHaveTextContent("I don't know your profile or experience yet");
    expect(within(notice).getByRole("link", { name: "Get started" })).toHaveAttribute(
      "href",
      "/welcome?step=profile",
    );
    // A note, not a gate: the chat can still be used.
    expect(screen.getByRole("textbox", { name: "Message to the copilot" })).toBeEnabled();
  });

  it("points to the missing step once the profile is there", async () => {
    serve(onboarding({ has_profile: true, next_step: "documents" }));
    renderSignedIn(<ChatView />);
    const notice = await screen.findByTestId("chat-setup-notice");
    expect(within(notice).getByRole("link", { name: "Continue setup" })).toHaveAttribute(
      "href",
      "/welcome?step=documents",
    );
  });

  it("says nothing once the setup is complete", async () => {
    const calls = serve(onboarding({ is_ready: true, has_profile: true, has_documents: true }));
    renderSignedIn(<ChatView />);
    await waitFor(() =>
      expect(callsTo(calls, "GET", "/api/v1/profile/onboarding")).toHaveLength(1),
    );
    await screen.findByRole("heading", { level: 2, name: "New chat" });
    expect(screen.queryByTestId("chat-setup-notice")).not.toBeInTheDocument();
  });
});
