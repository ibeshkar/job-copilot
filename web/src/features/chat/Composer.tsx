// What: the box the user types a message in, and the Send button.
// Why: - Enter sends, Shift+Enter starts a new line (and Enter while an input method is
//        composing a character does neither).
//      - While the copilot is working, or while an approval card is open, nothing can be
//        sent. The box is disabled and the reason replaces the hint under it (the box's
//        description, announced as a status), so the user knows what to do first.
//      - The label is visually hidden (the placeholder says what to type); Send is an icon
//        button named "Send". "Add documents" goes to Memory, where documents are added.
//      - The text stays in the box until the server accepted it; a refused message (too
//        long, empty) keeps the text and shows the reason under the box.
// Used by: Conversation.

"use client";

import { ActionIcon, Anchor, Textarea } from "@mantine/core";
import { IconSend } from "@tabler/icons-react";
import Link from "next/link";
import { type FormEvent, type KeyboardEvent, type Ref } from "react";

import { Icon } from "@/components";
import type { ApiError } from "@/lib/api";

import classes from "./chat.module.css";

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  /** Called with the text to send (never while blocked or empty). */
  onSend: (text: string) => void;
  /** Why nothing can be sent right now, or null when sending is possible. */
  blockedReason?: string | null;
  /** The start request is in flight. */
  sending?: boolean;
  /** Why the last message was not accepted. */
  error?: ApiError | null;
  /** The longest message the server accepts. */
  maxChars?: number;
  /** True when unsent text is kept in this browser. */
  hasDraft?: boolean;
  /** The box's placeholder ("Ask a follow-up…" once the chat has an answer). */
  placeholder?: string;
  ref?: Ref<HTMLTextAreaElement>;
}

export const SEND_HINT = "Enter sends. Shift+Enter starts a new line.";
export const FIRST_PLACEHOLDER = "Ask about your applications, your documents or a job posting";
export const FOLLOW_UP_PLACEHOLDER = "Ask a follow-up…";
export const DOCUMENTS_HREF = "/memory#documents";

export function Composer({
  value,
  onChange,
  onSend,
  blockedReason = null,
  sending = false,
  error = null,
  maxChars,
  hasDraft = false,
  placeholder = FIRST_PLACEHOLDER,
  ref,
}: ComposerProps) {
  const blocked = blockedReason !== null;
  const text = value.trim();
  const tooLong = maxChars !== undefined && value.length > maxChars;
  const fieldError = tooLong
    ? `This message is too long (${value.length} of ${maxChars} characters).`
    : (error?.fields.text ?? null);
  const canSend = !blocked && !sending && text.length > 0 && !tooLong;

  const send = (): void => {
    if (canSend) onSend(text);
  };

  const onSubmit = (event: FormEvent): void => {
    event.preventDefault();
    send();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send();
  };

  return (
    <form className={classes.composer} onSubmit={onSubmit} aria-label="Send a message">
      <div className={classes.composerBox}>
        <Textarea
          ref={ref}
          label="Message to the copilot"
          labelProps={{ className: classes.composerLabel }}
          description={blocked ? blockedReason : SEND_HINT}
          descriptionProps={{
            role: "status",
            "data-testid": "composer-note",
            "data-blocked": blocked ? "true" : undefined,
          }}
          inputWrapperOrder={["label", "input", "description", "error"]}
          placeholder={placeholder}
          value={value}
          onChange={(event) => onChange(event.currentTarget.value)}
          onKeyDown={onKeyDown}
          autosize
          minRows={1}
          maxRows={8}
          disabled={blocked || sending}
          error={fieldError}
          className={classes.composerField}
          classNames={{ input: classes.composerInput }}
          data-testid="composer-input"
        />
        <ActionIcon
          type="submit"
          size={40}
          radius="md"
          aria-label="Send"
          disabled={!canSend}
          loading={sending}
          className={classes.sendButton}
        >
          <Icon icon={IconSend} size={20} />
        </ActionIcon>
      </div>
      <div className={classes.composerFooter}>
        <p className={classes.composerNote}>
          {hasDraft && text.length > 0 && !sending ? "Unsent text is kept on this device." : ""}
        </p>
        <Anchor component={Link} href={DOCUMENTS_HREF} size="xs" className={classes.documentsLink}>
          Add documents
        </Anchor>
      </div>
    </form>
  );
}
