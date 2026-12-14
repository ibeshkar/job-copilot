// What: one chat: its messages, the turn that is running, the approval card, what failed and
//       how to continue, the tool switches and the composer.
// Why: a chat turn is a run on the server (a message, the answer to an approval, a retry).
//      This component starts it with one idempotency key per click, follows it, and reads the
//      thread again when it has finished. Everything shown comes from the server's saved
//      state, so a reload in the middle of a turn shows the same run, the same messages and
//      the same approval card, and never sends the message a second time.
//      - While a run is active or an approval card is open, nothing can be sent; the
//        composer says why.
//      - An approval is answered with the card's id and the decision only. If the server
//        says the waiting request changed, or that nothing is waiting, the state is read
//        again and shown; nothing is approved by that click.
//      - After a turn, focus goes to the approval card if one opened, otherwise back to the
//        composer.
// Used by: ChatView.

"use client";

import { Button, Skeleton, Title } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { EmptyState, ErrorAlert, RunProgress } from "@/components";
import {
  draftKey,
  runStorageKey,
  useDraftAutosave,
  useStartRun,
  useTrackedRun,
  useUser,
} from "@/hooks";
import { initials } from "@/components/shell/initials";
import { boardKeys, fetchBoard, type Board } from "@/features/board/api";
import type { ApiError } from "@/lib/api";
import { writeStored } from "@/lib/browser-storage";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import {
  chatKeys,
  chatSubject,
  createThread,
  fetchApproval,
  fetchChatConfig,
  fetchChatTools,
  fetchThread,
  startApprovalDecision,
  startMessage,
  startRetry,
  type ChatApprovalState,
  type ChatConfig,
  type ChatTool,
  type ChatTurnResult,
  type PendingApproval,
  type Thread,
} from "./api";
import { ApprovalCard, type Decision } from "./ApprovalCard";
import classes from "./chat.module.css";
import { Composer, FIRST_PLACEHOLDER, FOLLOW_UP_PLACEHOLDER } from "./Composer";
import { explainFailure, KEPT_NOTE } from "./format";
import { MessageList } from "./MessageList";
import { NEW_CHAT_HREF } from "./ThreadList";
import { useRunSettled } from "./useRunSettled";
import { enabledToolNames, ToolToggles } from "./ToolToggles";

export const BLOCKED_RUNNING =
  "The copilot is working on your last message. You can send the next one when it has finished.";
export const BLOCKED_APPROVAL =
  "Approve or decline the request above first. A new message can't be sent while it is waiting.";
export const BLOCKED_DECIDING = "Sending your decision…";
export const BLOCKED_SETTLING = "Loading the answer…";
export const BLOCKED_LOADING = "Loading this chat…";

export const CHANGED_NOTICE =
  "The request changed while you were deciding. Nothing was approved or declined. This is what is waiting now.";
export const NOT_WAITING_NOTICE =
  "Nothing is waiting for your approval any more: it was already answered or withdrawn. Your click changed nothing.";

/** The message just sent, shown until the server's copy of the thread includes it. */
export interface OptimisticMessage {
  threadId: string;
  text: string;
  /** How many messages the thread had when this one was sent. */
  baseCount: number;
}

export interface ConversationProps {
  /** The open chat, or null for a new one (the first message creates it). */
  threadId: string | null;
  /** The first message created this chat: open it. */
  onThreadCreated: (threadId: string) => void;
  optimistic: OptimisticMessage | null;
  onOptimisticChange: (message: OptimisticMessage | null) => void;
}

const RUN_TITLES: Record<string, string> = {
  chat: "Answering your message",
  chat_approval: "Carrying out your decision",
  chat_retry: "Continuing the answer",
};

function FailureHelp({
  code,
  canRetry,
  onRetry,
  retrying,
  retryError,
}: {
  code: string | null | undefined;
  canRetry: boolean;
  onRetry: () => void;
  retrying: boolean;
  retryError: ApiError | null;
}) {
  const explanation = explainFailure(code);
  return (
    <div className={classes.failureHelp} data-testid="turn-failure" data-error-code={code ?? ""}>
      <p>
        {explanation.what} {KEPT_NOTE}
      </p>
      {canRetry ? (
        <>
          <p>
            Continue picks the answer up from its last saved step; your message is not sent again.
          </p>
          <ErrorAlert error={retryError} title="Couldn't continue the answer" />
          <Button variant="default" size="xs" onClick={onRetry} loading={retrying}>
            Continue the answer
          </Button>
        </>
      ) : (
        <p>{explanation.otherwise}</p>
      )}
    </div>
  );
}

export function Conversation({
  threadId,
  onThreadCreated,
  optimistic,
  onOptimisticChange,
}: ConversationProps) {
  const user = useUser();
  const queryClient = useQueryClient();
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const cardRef = useRef<HTMLElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  // The chat created for the first message of a new conversation (reused if that message
  // is refused and sent again, so no empty chats pile up).
  const createdId = useRef<string | null>(null);
  const lastSent = useRef<{ threadId: string; text: string; baseCount: number } | null>(null);

  const [text, setText] = useState("");
  const [focusAfterTurn, setFocusAfterTurn] = useState(0);
  const [deciding, setDeciding] = useState<Decision | null>(null);

  // ------------------------------------------------------------ data

  const config = useQuery<ChatConfig, ApiError>({
    queryKey: chatKeys.config,
    queryFn: ({ signal }) => fetchChatConfig(signal),
    staleTime: 5 * 60_000,
  });
  const tools = useQuery<ChatTool[], ApiError>({
    queryKey: chatKeys.tools,
    queryFn: ({ signal }) => fetchChatTools(signal),
  });
  const thread = useQuery<Thread, ApiError>({
    queryKey: chatKeys.thread(threadId ?? "new"),
    queryFn: ({ signal }) => fetchThread(threadId ?? "", signal),
    enabled: threadId !== null,
  });
  const approval = useQuery<ChatApprovalState, ApiError>({
    queryKey: chatKeys.approval(threadId ?? "new"),
    queryFn: ({ signal }) => fetchApproval(threadId ?? "", signal),
    enabled: threadId !== null && thread.isSuccess,
  });

  const refresh = useCallback(async (): Promise<void> => {
    if (threadId === null) return;
    // The approval query's key starts with the thread's key: both are read again.
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: chatKeys.thread(threadId) }),
      queryClient.invalidateQueries({ queryKey: chatKeys.threads, exact: true }),
    ]);
  }, [queryClient, threadId]);

  // ------------------------------------------------------------ the run of this chat

  const tracked = useTrackedRun<ChatTurnResult>(threadId === null ? null : chatSubject(threadId), {
    initialRun: thread.data?.latest_run,
  });

  const enabledTools = enabledToolNames(tools.data);

  const sender = useStartRun<{ text: string }, ChatTurnResult>({
    start: async (variables, context) => {
      let id = threadId ?? createdId.current;
      if (id === null) {
        id = (await createThread()).id;
        createdId.current = id;
        void queryClient.invalidateQueries({ queryKey: chatKeys.threads, exact: true });
      }
      lastSent.current = {
        threadId: id,
        text: variables.text,
        baseCount: thread.data?.messages.length ?? 0,
      };
      return startMessage({ threadId: id, text: variables.text, tools: enabledTools }, context);
    },
    onStarted: (run) => {
      const sent = lastSent.current;
      setText("");
      if (sent === null) return;
      onOptimisticChange(sent);
      if (threadId === null) {
        // The new chat's page follows this run from the id remembered for its subject.
        writeStored("session", runStorageKey(chatSubject(sent.threadId)), run.id);
        void queryClient.invalidateQueries({ queryKey: chatKeys.threads, exact: true });
        onThreadCreated(sent.threadId);
      } else {
        tracked.track(run);
      }
    },
    onError: (error) => {
      // An approval card opened, or a turn started, somewhere else: show what is there now.
      if (error.code === "approval_pending" || error.code === "busy") void refresh();
    },
  });

  const decider = useStartRun<{ approvalId: string; decision: Decision }, ChatTurnResult>({
    start: (variables, context) =>
      startApprovalDecision({ threadId: threadId ?? "", ...variables }, context),
    onStarted: tracked.track,
    onError: () => {
      setDeciding(null);
      // approval_changed / not_waiting / busy: read what is waiting now and show that.
      void refresh();
    },
  });

  const retrier = useStartRun<void, ChatTurnResult>({
    start: (_variables, context) => startRetry({ threadId: threadId ?? "" }, context),
    onStarted: tracked.track,
    onError: () => void refresh(),
  });

  // ------------------------------------------------------------ derived state

  const messages = thread.data?.messages ?? [];
  // "Compare with …" names another employer on the board: read only when a salary card shows.
  const hasSalaryCard = messages.some((m) =>
    (m.tools ?? []).some((t) => t.card?.kind === "salary"),
  );
  const board = useQuery<Board, ApiError>({
    queryKey: boardKeys.board,
    queryFn: ({ signal }) => fetchBoard(signal),
    enabled: hasSalaryCard,
  });
  const boardCompanies = (board.data?.columns ?? []).flatMap((column) =>
    column.cards.map((card) => card.company),
  );
  const pending: PendingApproval | null =
    (approval.data !== undefined ? approval.data.pending : thread.data?.pending_approval) ?? null;
  const run = tracked.run;
  // Between "the server accepted it" and the first poll the run is not known yet: still busy.
  const runActive = tracked.isActive || tracked.isLoading;
  const runFailed = run !== null && (run.status === "failed" || run.status === "interrupted");

  // When the run has finished, the thread is read again (once per run): that shows the
  // answer, also after a reload in the middle of a turn. Then focus moves on (see below).
  const settling = useRunSettled({
    run,
    active: runActive,
    known: thread.data ? (thread.data.latest_run ?? null) : undefined,
    refresh,
    onSettled: () => {
      onOptimisticChange(null);
      setDeciding(null);
      setFocusAfterTurn((count) => count + 1);
    },
  });

  const canRetry = (thread.data?.can_retry ?? false) && !runActive && !settling;
  const showCard = pending !== null && !runActive && !settling;

  const pendingUserText =
    optimistic !== null &&
    optimistic.threadId === threadId &&
    messages.length <= optimistic.baseCount
      ? optimistic.text
      : null;

  const loadingThread = threadId !== null && thread.isPending && pendingUserText === null;

  let blockedReason: string | null = null;
  if (runActive) blockedReason = BLOCKED_RUNNING;
  else if (deciding !== null) blockedReason = BLOCKED_DECIDING;
  else if (settling) blockedReason = BLOCKED_SETTLING;
  else if (pending !== null) blockedReason = BLOCKED_APPROVAL;
  else if (loadingThread) blockedReason = BLOCKED_LOADING;
  else if (retrier.isStarting) blockedReason = BLOCKED_RUNNING;

  // ------------------------------------------------------------ unsent text

  const draft = useDraftAutosave(
    draftKey({ userId: user.id, resource: `chat:${threadId ?? "new"}`, revision: 0 }),
    text,
    { onRestore: (value) => setText(value) },
  );
  const { flush: flushDraft } = draft;
  useEffect(() => {
    // An emptied box (the message was sent) removes the stored text at once.
    if (text === "") flushDraft();
  }, [text, flushDraft]);

  // ------------------------------------------------------------ focus and scrolling

  const pendingId = showCard ? pending.approval_id : null;
  const pendingIdRef = useRef(pendingId);
  useEffect(() => {
    pendingIdRef.current = pendingId;
  }, [pendingId]);
  // The first message of a new chat opens the chat under its id, which mounts this component
  // afresh: its turn may finish before (or while) this copy loads. Once it has, focus moves on
  // as after any turn sent here (a chat merely opened from the list is not "created here").
  const createdHere = useRef(
    optimistic !== null && threadId !== null && optimistic.threadId === threadId,
  );
  const threadLoaded = thread.data !== undefined;
  useEffect(() => {
    if (!createdHere.current || !threadLoaded || runActive || settling) return;
    createdHere.current = false;
    onOptimisticChange(null);
    setFocusAfterTurn((count) => count + 1);
  }, [threadLoaded, runActive, settling, onOptimisticChange]);

  useEffect(() => {
    // Only after a turn finished here: a card found on page load must not steal focus.
    if (focusAfterTurn === 0) return;
    if (pendingIdRef.current !== null) cardRef.current?.focus();
    else composerRef.current?.focus();
  }, [focusAfterTurn]);

  const runStatus = run?.status ?? null;
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" });
  }, [messages.length, pendingUserText, pendingId, runStatus]);

  // ------------------------------------------------------------ actions

  const send = (message: string): void => {
    decider.reset();
    retrier.reset();
    sender.start({ text: message });
  };

  const decide = (decision: Decision): void => {
    if (pending === null) return;
    setDeciding(decision);
    decider.start({ approvalId: pending.approval_id, decision });
  };

  const fillPrompt = (prompt: string): void => {
    setText(prompt);
    composerRef.current?.focus();
  };

  // ------------------------------------------------------------ render

  if (threadId !== null && thread.error?.isNotFound) {
    return (
      <EmptyState
        title="This chat doesn't exist any more"
        description="It may have been deleted, or the link is from another account."
        headingLevel={2}
        action={
          <Button component={Link} href={NEW_CHAT_HREF}>
            Start a new chat
          </Button>
        }
      />
    );
  }

  const decisionCode = decider.error?.code ?? null;
  const changedNotice =
    decisionCode === "approval_changed" ? (
      <p className={classes.notice} role="alert" data-testid="approval-changed">
        {CHANGED_NOTICE}
      </p>
    ) : null;
  const decisionError =
    decisionCode !== null && decisionCode !== "approval_changed" && decisionCode !== "not_waiting"
      ? decider.error
      : null;

  const title = sanitizeUntrustedText(thread.data?.title, { maxChars: 80 }) || "New chat";
  const starterPrompts = config.data?.starter_prompts ?? [];
  const isEmpty = !loadingThread && messages.length === 0 && pendingUserText === null && !runActive;
  const sendError =
    sender.error !== null && sender.error.fields.text === undefined ? sender.error : null;

  return (
    <section className={classes.conversation} aria-labelledby="chat-thread-title">
      <div className={classes.scroller} data-testid="chat-scroll">
        <Title order={2} size="h4" id="chat-thread-title" className={classes.threadHeading}>
          {title}
        </Title>

        {threadId !== null && thread.error && !thread.error.isNotFound ? (
          <ErrorAlert
            error={thread.error}
            title="Couldn't load this chat"
            onRetry={() => void thread.refetch()}
          />
        ) : null}

        {loadingThread ? (
          <div role="status" aria-label="Loading this chat">
            <Skeleton height={56} mb="sm" />
            <Skeleton height={96} mb="sm" />
            <Skeleton height={56} />
          </div>
        ) : null}

        {isEmpty && !thread.error ? (
          <EmptyState
            title="Ask the copilot"
            description="It answers from your documents and your board, and it asks before it changes a card or opens a link you didn't paste. Pick an example to put it in the message box, or write your own."
            headingLevel={3}
            secondaryAction={
              starterPrompts.length > 0 ? (
                <>
                  {starterPrompts.slice(0, 3).map((prompt) => (
                    <Button
                      key={prompt}
                      variant="default"
                      onClick={() => fillPrompt(prompt)}
                      aria-label={`Use the example: ${prompt}`}
                      disabled={blockedReason !== null}
                      classNames={{ root: classes.exampleButton, label: classes.exampleLabel }}
                    >
                      {prompt}
                    </Button>
                  ))}
                </>
              ) : undefined
            }
          />
        ) : null}

        {messages.length > 0 || pendingUserText !== null ? (
          <MessageList
            messages={messages}
            pendingUserText={pendingUserText}
            awaitingApproval={pending !== null}
            running={runActive}
            threadId={threadId}
            userInitials={initials(user.display_name || user.email)}
            boardCompanies={boardCompanies}
            onFollowUp={send}
            followUpsDisabled={blockedReason !== null || sender.isStarting}
          />
        ) : null}

        <RunProgress
          run={run}
          title={RUN_TITLES[run?.kind ?? ""] ?? "Working"}
          pollError={tracked.pollError}
          hideWhenSucceeded
          headingLevel={3}
        >
          {runFailed && !settling ? (
            <FailureHelp
              code={run.error_code}
              canRetry={canRetry}
              onRetry={() => retrier.start()}
              retrying={retrier.isStarting}
              retryError={retrier.error}
            />
          ) : null}
        </RunProgress>

        {canRetry && !runFailed ? (
          <div className={classes.brokenOff} role="status">
            <p className={classes.brokenOffTitle}>The last answer didn&apos;t finish.</p>
            <FailureHelp
              code="interrupted"
              canRetry
              onRetry={() => retrier.start()}
              retrying={retrier.isStarting}
              retryError={retrier.error}
            />
          </div>
        ) : null}

        {decisionCode === "not_waiting" && !showCard ? (
          <p className={classes.notice} role="alert" data-testid="approval-not-waiting">
            {NOT_WAITING_NOTICE}
          </p>
        ) : null}

        {showCard ? (
          <ApprovalCard
            ref={cardRef}
            approval={pending}
            onDecide={decide}
            deciding={deciding}
            error={decisionError}
            notice={changedNotice}
          />
        ) : null}

        <div ref={endRef} />
      </div>

      <div className={classes.composerDock}>
        <ErrorAlert error={sendError} title="Your message wasn't sent" hideFields />
        <ToolToggles
          tools={tools.data}
          loadError={tools.error}
          onRetryLoad={() => void tools.refetch()}
          disabled={runActive}
        />
        <Composer
          ref={composerRef}
          value={text}
          onChange={setText}
          onSend={send}
          blockedReason={blockedReason}
          sending={sender.isStarting}
          error={sender.error}
          maxChars={config.data?.max_chars}
          hasDraft={draft.hasDraft}
          placeholder={messages.length > 0 ? FOLLOW_UP_PLACEHOLDER : FIRST_PLACEHOLDER}
        />
      </div>
    </section>
  );
}
