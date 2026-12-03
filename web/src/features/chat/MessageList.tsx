// What: the conversation: the user's messages and the copilot's answers, oldest first, each
//       answer with the tools it used.
// Why: - It is a `role="log"` region, so a screen reader announces a new answer when it
//        arrives without moving focus.
//      - Every text is rendered as plain text with its line breaks (no Markdown, no HTML, no
//        automatic links): the copilot's answer can quote web pages and postings.
//      - Who is speaking is a word ("You", "Copilot"), not only a colour or a side.
// Used by: Conversation.

import { UntrustedText } from "@/components";

import type { ChatMessage } from "./api";
import classes from "./chat.module.css";
import { ToolUseList } from "./ToolUseList";

export interface MessageListProps {
  messages: ChatMessage[];
  /** The message just sent, shown until the server's copy of the thread includes it. */
  pendingUserText?: string | null;
  /** An approval card is open for the newest answer. */
  awaitingApproval?: boolean;
  /** A run is working on the newest answer. */
  running?: boolean;
}

function Turn({
  message,
  newest,
  awaitingApproval,
  running,
}: {
  message: ChatMessage;
  newest: boolean;
  awaitingApproval: boolean;
  running: boolean;
}) {
  const isUser = message.role === "user";
  const tools = message.tools ?? [];
  return (
    <article
      className={classes.turn}
      data-role={message.role}
      data-testid={`turn-${message.role}`}
      aria-label={isUser ? "You said" : "Copilot answered"}
    >
      <p className={classes.speaker}>{isUser ? "You" : "Copilot"}</p>
      {!isUser ? (
        <ToolUseList
          tools={tools}
          context={{ awaitingApproval: newest && awaitingApproval, running: newest && running }}
        />
      ) : null}
      <UntrustedText
        text={message.text}
        as="div"
        className={classes.turnText}
        fallback={
          !isUser && tools.length === 0 ? (
            <p className={classes.muted}>(The copilot sent no text.)</p>
          ) : null
        }
      />
    </article>
  );
}

export function MessageList({
  messages,
  pendingUserText = null,
  awaitingApproval = false,
  running = false,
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
      {messages.map((message, index) => (
        <Turn
          key={index}
          message={message}
          newest={index === lastIndex && pendingUserText === null}
          awaitingApproval={awaitingApproval}
          running={running}
        />
      ))}
      {pendingUserText !== null ? (
        <article
          className={classes.turn}
          data-role="user"
          data-testid="turn-user"
          data-pending="true"
          aria-label="You said"
        >
          <p className={classes.speaker}>You</p>
          <UntrustedText text={pendingUserText} as="div" className={classes.turnText} />
        </article>
      ) : null}
    </div>
  );
}
