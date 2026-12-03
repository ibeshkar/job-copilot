// What: the user's chats, most recently used first, with "New chat" and a delete button per
//       chat.
// Why: each chat is a link (`/chat?thread=…`), so it can be opened in a new tab, the open
//      chat survives a reload, and the browser's Back button works. The open chat is marked
//      with `aria-current`. Deleting asks first and says that the messages are removed.
// Used by: ChatView (as a sidebar on wide screens, in a drawer on narrow ones).

"use client";

import { ActionIcon, Button, Skeleton } from "@mantine/core";
import { IconPlus, IconTrash } from "@tabler/icons-react";
import Link from "next/link";

import { ErrorAlert } from "@/components";
import type { ApiError } from "@/lib/api";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import type { ThreadSummary } from "./api";
import classes from "./chat.module.css";
import { formatWhen } from "./format";

export const NEW_CHAT_HREF = "/chat";

export function threadHref(threadId: string): string {
  return `/chat?thread=${encodeURIComponent(threadId)}`;
}

export interface ThreadListProps {
  threads: ThreadSummary[] | undefined;
  selectedId: string | null;
  error?: ApiError | null;
  onRetry?: () => void;
  /** Called when a chat or "New chat" is chosen (the drawer closes itself with it). */
  onNavigate?: () => void;
  onDelete: (thread: ThreadSummary) => void;
}

export function ThreadList({
  threads,
  selectedId,
  error = null,
  onRetry,
  onNavigate,
  onDelete,
}: ThreadListProps) {
  return (
    <nav className={classes.threads} aria-label="Chats">
      <Button
        component={Link}
        href={NEW_CHAT_HREF}
        variant="default"
        leftSection={<IconPlus size={16} aria-hidden="true" />}
        onClick={onNavigate}
        fullWidth
      >
        New chat
      </Button>
      <ErrorAlert error={error} title="Couldn't load your chats" onRetry={onRetry} />
      {threads === undefined && !error ? (
        <div role="status" aria-label="Loading your chats">
          <Skeleton height={36} mb={6} />
          <Skeleton height={36} mb={6} />
          <Skeleton height={36} />
        </div>
      ) : null}
      {threads !== undefined && threads.length === 0 ? (
        <p className={classes.muted}>No chats yet. Your first message starts one.</p>
      ) : null}
      {threads !== undefined && threads.length > 0 ? (
        <ul className={classes.threadList}>
          {threads.map((thread) => {
            const title = sanitizeUntrustedText(thread.title, { maxChars: 80 }) || "New chat";
            const selected = thread.id === selectedId;
            return (
              <li
                key={thread.id}
                className={classes.threadItem}
                data-selected={selected || undefined}
              >
                <Link
                  href={threadHref(thread.id)}
                  className={classes.threadLink}
                  aria-current={selected ? "page" : undefined}
                  onClick={onNavigate}
                >
                  <span className={classes.threadTitle}>{title}</span>
                  <span className={classes.threadWhen}>{formatWhen(thread.updated_at)}</span>
                </Link>
                <ActionIcon
                  variant="subtle"
                  color="gray"
                  aria-label={`Delete chat “${title}”`}
                  onClick={() => onDelete(thread)}
                >
                  <IconTrash size={16} aria-hidden="true" />
                </ActionIcon>
              </li>
            );
          })}
        </ul>
      ) : null}
    </nav>
  );
}
