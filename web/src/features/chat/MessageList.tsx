// What: the conversation: the user's messages (bubbles on the right with their initials) and
//       the copilot's answers (on the left with the logo mark): the cards of the tools it used,
//       the answer in a safe Markdown subset, the tools it used, Copy / 👍 / 👎, and under the
//       newest answer a few follow-up questions.
// Why: - It is a `role="log"` region, so a screen reader announces a new answer when it
//        arrives without moving focus.
//      - The user's text and tool results stay plain text. The answer is Markdown made of
//        elements only (<SafeMarkdown>): no HTML is ever interpreted, links are http(s) only.
//      - Who is speaking is a word ("You", "Copilot"), not only a colour or a side.
//      - Follow-ups are templates (followUps.ts): offering them costs no model call.
// Used by: Conversation.

import { Button, VisuallyHidden } from "@mantine/core";
import { IconSendFilled } from "@tabler/icons-react";

import { Icon, UntrustedText } from "@/components";

import { AnswerActions } from "./AnswerActions";
import type { ChatMessage } from "./api";
import classes from "./chat.module.css";
import { followUps, type FollowUp } from "./followUps";
import { SafeMarkdown } from "./SafeMarkdown";
import { ToolCards } from "./ToolCards";
import { ToolUseList } from "./ToolUseList";

export interface MessageListProps {
  messages: ChatMessage[];
  /** The message just sent, shown until the server's copy of the thread includes it. */
  pendingUserText?: string | null;
  /** An approval card is open for the newest answer. */
  awaitingApproval?: boolean;
  /** A run is working on the newest answer. */
  running?: boolean;
  /** The open chat: answers can be rated in it. */
  threadId?: string | null;
  /** The user's initials for their bubbles. */
  userInitials?: string;
  /** Employers on the user's board, newest first (for "Compare with …"). */
  boardCompanies?: string[];
  /** Sends a follow-up as the next message; follow-ups are hidden without it. */
  onFollowUp?: (prompt: string) => void;
  /** Nothing can be sent right now (a run, an approval card, …). */
  followUpsDisabled?: boolean;
}

function CopilotMark() {
  return (
    <span className={classes.copilotMark} aria-hidden="true">
      <Icon icon={IconSendFilled} size={20} />
    </span>
  );
}

function UserTurn({
  text,
  initials,
  pending,
}: {
  text: string;
  initials: string;
  pending?: boolean;
}) {
  return (
    <article
      className={classes.turn}
      data-role="user"
      data-testid="turn-user"
      data-pending={pending ? "true" : undefined}
      aria-label="You said"
    >
      <span className={classes.userAvatar} aria-hidden="true">
        {initials}
      </span>
      <div className={classes.bubble}>
        <VisuallyHidden>You</VisuallyHidden>
        <UntrustedText text={text} as="div" className={classes.turnText} />
      </div>
    </article>
  );
}

function FollowUps({
  items,
  onPick,
  disabled,
}: {
  items: FollowUp[];
  onPick: (prompt: string) => void;
  disabled: boolean;
}) {
  if (items.length === 0) return null;
  return (
    <div className={classes.followUps} role="group" aria-label="Follow-up questions">
      {items.map((item) => (
        <Button
          key={item.label}
          variant="default"
          size="sm"
          radius="md"
          className={classes.followUp}
          onClick={() => onPick(item.prompt)}
          disabled={disabled}
          title={item.prompt}
          aria-label={`Ask: ${item.prompt}`}
        >
          {item.label}
        </Button>
      ))}
    </div>
  );
}

function AnswerTurn({
  message,
  newest,
  awaitingApproval,
  running,
  threadId,
  boardCompanies,
  onFollowUp,
  followUpsDisabled,
}: {
  message: ChatMessage;
  newest: boolean;
  awaitingApproval: boolean;
  running: boolean;
  threadId: string | null;
  boardCompanies: string[];
  onFollowUp?: (prompt: string) => void;
  followUpsDisabled: boolean;
}) {
  const tools = message.tools ?? [];
  const offered = newest && onFollowUp ? followUps(tools, boardCompanies) : [];
  return (
    <article
      className={classes.turn}
      data-role="assistant"
      data-testid="turn-assistant"
      aria-label="Copilot answered"
      data-message-id={message.id || undefined}
    >
      <CopilotMark />
      <div className={classes.answer}>
        <p className={classes.speaker}>Copilot</p>
        <ToolCards tools={tools} />
        <SafeMarkdown
          text={message.text}
          className={classes.turnText}
          fallback={
            tools.length === 0 ? <p className={classes.muted}>(The copilot sent no text.)</p> : null
          }
        />
        <ToolUseList
          tools={tools}
          context={{ awaitingApproval: newest && awaitingApproval, running: newest && running }}
        />
        {threadId && message.id && message.text ? (
          <AnswerActions
            threadId={threadId}
            messageId={message.id}
            text={message.text}
            feedback={message.feedback}
          />
        ) : null}
        {onFollowUp ? (
          <FollowUps items={offered} onPick={onFollowUp} disabled={followUpsDisabled} />
        ) : null}
      </div>
    </article>
  );
}

export function MessageList({
  messages,
  pendingUserText = null,
  awaitingApproval = false,
  running = false,
  threadId = null,
  userInitials = "",
  boardCompanies = [],
  onFollowUp,
  followUpsDisabled = false,
}: MessageListProps) {
  const lastIndex = messages.length - 1;
  return (
    <div
      className={classes.log}
      role="log"
      aria-label="Conversation"
      aria-live="polite"
      aria-relevant="additions text"
    >
      {messages.map((message, index) =>
        message.role === "user" ? (
          <UserTurn key={message.id || index} text={message.text} initials={userInitials} />
        ) : (
          <AnswerTurn
            key={message.id || index}
            message={message}
            newest={index === lastIndex && pendingUserText === null}
            awaitingApproval={awaitingApproval}
            running={running}
            threadId={threadId}
            boardCompanies={boardCompanies}
            onFollowUp={onFollowUp}
            followUpsDisabled={followUpsDisabled}
          />
        ),
      )}
      {pendingUserText !== null ? (
        <UserTurn text={pendingUserText} initials={userInitials} pending />
      ) : null}
    </div>
  );
}
