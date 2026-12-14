// What: the Copilot chat page: the open conversation (about 70 %) and Recent chats (about
//       30 %, on the right), "New chat" as the header's primary action.
// Why: the open chat is in the address (`/chat?thread=…`), so a reload, the Back button and
//      a second tab all show the same chat. `/chat` without it is a new conversation; its
//      first message creates the chat. On narrow screens the list opens in a drawer (focus
//      is trapped in it, Escape closes it, focus returns to the "Recent chats" button).
//      The page fills the window (RULES): the conversation and the list scroll on their own
//      and the composer stays at the bottom of the conversation.
// Used by: src/app/(app)/chat/page.tsx.

"use client";

import { Button, Drawer, Title } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconMessages, IconPlus } from "@tabler/icons-react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ConfirmDialog, Icon, PageHeader } from "@/components";
import type { ApiError } from "@/lib/api";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import { chatKeys, deleteThread, fetchThreads, type ThreadSummary } from "./api";
import classes from "./chat.module.css";
import { Conversation, type OptimisticMessage } from "./Conversation";
import { SetupNotice } from "./SetupNotice";
import { NEW_CHAT_HREF, threadHref, ThreadList } from "./ThreadList";

export const THREAD_PARAM = "thread";

export function ChatView() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const threadId = useSearchParams().get(THREAD_PARAM) || null;
  const [drawerOpened, drawer] = useDisclosure(false);
  const [toDelete, setToDelete] = useState<ThreadSummary | null>(null);
  const [optimistic, setOptimistic] = useState<OptimisticMessage | null>(null);

  const threads = useQuery<ThreadSummary[], ApiError>({
    queryKey: chatKeys.threads,
    queryFn: ({ signal }) => fetchThreads(signal),
  });

  const remove = useMutation<void, ApiError, ThreadSummary>({
    mutationFn: (thread) => deleteThread(thread.id),
    onSuccess: (_data, thread) => {
      setToDelete(null);
      void queryClient.invalidateQueries({ queryKey: chatKeys.threads, exact: true });
      notifications.show({ message: "Chat deleted." });
      if (thread.id === threadId) {
        // The open chat is still on screen until the address changes: removing its data now
        // would make it read the deleted chat again (a 404). It is removed once it is left.
        leftDeleted.current = thread.id;
        router.replace(NEW_CHAT_HREF);
      } else {
        queryClient.removeQueries({ queryKey: chatKeys.thread(thread.id) });
      }
    },
  });

  const leftDeleted = useRef<string | null>(null);
  useEffect(() => {
    const deleted = leftDeleted.current;
    if (deleted === null || deleted === threadId) return;
    leftDeleted.current = null;
    queryClient.removeQueries({ queryKey: chatKeys.thread(deleted) });
  }, [threadId, queryClient]);

  const closeDelete = (): void => {
    setToDelete(null);
    remove.reset();
  };

  const list = (onNavigate?: () => void) => (
    <ThreadList
      threads={threads.data}
      selectedId={threadId}
      error={threads.error}
      onRetry={() => void threads.refetch()}
      onNavigate={onNavigate}
      onDelete={setToDelete}
    />
  );

  const deleteTitle = sanitizeUntrustedText(toDelete?.title, { maxChars: 80 }) || "New chat";

  return (
    <div data-fill-viewport data-testid="chat-page">
      <PageHeader
        title="Copilot Chat"
        description="Ask about your applications. The copilot asks before it changes anything."
        action={
          <Button
            component={Link}
            href={NEW_CHAT_HREF}
            leftSection={<Icon icon={IconPlus} size={20} />}
          >
            New chat
          </Button>
        }
        secondaryActions={
          <Button
            variant="default"
            hiddenFrom="sm"
            leftSection={<Icon icon={IconMessages} size={16} />}
            onClick={drawer.open}
            aria-haspopup="dialog"
          >
            Recent chats
          </Button>
        }
      />
      <SetupNotice />
      <div className={classes.layout}>
        <div className={classes.main}>
          <Conversation
            key={threadId ?? "new"}
            threadId={threadId}
            onThreadCreated={(id) => router.replace(threadHref(id))}
            optimistic={optimistic}
            onOptimisticChange={setOptimistic}
          />
        </div>
        <aside className={classes.sidebar} aria-labelledby="recent-chats-title">
          <Title order={2} size="h4" id="recent-chats-title" className={classes.sidebarTitle}>
            Recent chats
          </Title>
          {list()}
        </aside>
      </div>

      <Drawer
        opened={drawerOpened}
        onClose={drawer.close}
        title="Recent chats"
        position="right"
        size="20rem"
        closeButtonProps={{ "aria-label": "Close the list of chats" }}
      >
        {list(drawer.close)}
      </Drawer>

      <ConfirmDialog
        opened={toDelete !== null}
        onClose={closeDelete}
        onConfirm={() => {
          if (toDelete) remove.mutate(toDelete);
        }}
        title="Delete this chat?"
        confirmLabel="Delete chat"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        “{deleteTitle}” and all its messages will be removed. This can&apos;t be undone. Changes the
        copilot already made to your board stay.
      </ConfirmDialog>
    </div>
  );
}
