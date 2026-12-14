// What: the row under an answer: Copy (the answer's plain text), 👍 and 👎. 👎 opens a small
//       form for an optional note. A pressed thumb, clicked again, takes the rating back.
// Why: ratings are how a bad answer is found again later: the server stores each one with
//      the answer's id, model and prompt versions. The buttons say what they do in words
//      (accessible names) and show their state with `aria-pressed`, not only with colour.
// Used by: MessageList.

"use client";

import { ActionIcon, Button, Popover, Textarea, Tooltip } from "@mantine/core";
import { IconCheck, IconCopy, IconThumbDown, IconThumbUp } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorAlert, Icon } from "@/components";
import type { ApiError } from "@/lib/api";

import { chatKeys, clearRating, rateAnswer, type AnswerFeedback, type Rating } from "./api";
import classes from "./chat.module.css";

export const NOTE_MAX_CHARS = 500;

export interface AnswerActionsProps {
  threadId: string;
  messageId: string;
  /** The answer's text, copied as it is. */
  text: string;
  feedback: AnswerFeedback | null | undefined;
}

export function AnswerActions({ threadId, messageId, text, feedback }: AnswerActionsProps) {
  const queryClient = useQueryClient();
  const [copied, setCopied] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(feedback?.note ?? "");
  const current = feedback?.rating ?? null;

  const save = useMutation<unknown, ApiError, { rating: Rating | null; note?: string }>({
    mutationFn: ({ rating, note: value }) =>
      rating === null
        ? clearRating({ threadId, messageId })
        : rateAnswer({ threadId, messageId, rating, note: value }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: chatKeys.thread(threadId) }),
  });

  const copy = async (): Promise<void> => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  const thumb = (rating: Rating): void => {
    if (current === rating) {
      save.mutate({ rating: null });
      setNoteOpen(false);
      return;
    }
    save.mutate({ rating, note: rating === "down" ? note : "" });
    setNoteOpen(rating === "down");
  };

  return (
    <div className={classes.answerActions} data-testid="answer-actions">
      <Tooltip label={copied ? "Copied" : "Copy the answer"} withArrow>
        <ActionIcon
          variant="subtle"
          color="gray"
          aria-label={copied ? "Copied" : "Copy the answer"}
          onClick={() => void copy()}
          disabled={!text}
        >
          <Icon icon={copied ? IconCheck : IconCopy} size={20} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label="Good answer" withArrow>
        <ActionIcon
          variant={current === "up" ? "light" : "subtle"}
          color={current === "up" ? undefined : "gray"}
          aria-label="Good answer"
          aria-pressed={current === "up"}
          onClick={() => thumb("up")}
          loading={save.isPending && save.variables?.rating === "up"}
        >
          <Icon icon={IconThumbUp} size={20} />
        </ActionIcon>
      </Tooltip>
      <Popover
        opened={noteOpen}
        onChange={setNoteOpen}
        position="bottom-start"
        withArrow
        trapFocus
        returnFocus
      >
        <Popover.Target>
          <ActionIcon
            variant={current === "down" ? "light" : "subtle"}
            color={current === "down" ? undefined : "gray"}
            aria-label="Bad answer"
            aria-pressed={current === "down"}
            aria-expanded={noteOpen}
            onClick={() => thumb("down")}
            loading={save.isPending && save.variables?.rating === "down"}
          >
            <Icon icon={IconThumbDown} size={20} />
          </ActionIcon>
        </Popover.Target>
        <Popover.Dropdown>
          <form
            className={classes.noteForm}
            onSubmit={(event) => {
              event.preventDefault();
              save.mutate(
                { rating: "down", note: note.trim() },
                { onSuccess: () => setNoteOpen(false) },
              );
            }}
          >
            <Textarea
              label="What was wrong? (optional)"
              value={note}
              onChange={(event) => setNote(event.currentTarget.value)}
              maxLength={NOTE_MAX_CHARS}
              autosize
              minRows={2}
              maxRows={6}
              data-autofocus
            />
            <div className={classes.noteButtons}>
              <Button variant="default" size="xs" onClick={() => setNoteOpen(false)}>
                Close
              </Button>
              <Button type="submit" size="xs" loading={save.isPending}>
                Save note
              </Button>
            </div>
          </form>
        </Popover.Dropdown>
      </Popover>
      <ErrorAlert error={save.error} title="Your rating wasn't saved" />
    </div>
  );
}
