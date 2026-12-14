// What: the help page: "Search guides…", the guided tutorials with their practice mode
//       (TutorialPlayer.tsx), then the FAQ, the privacy note and a help bot that answers from the
//       user guide.
// Why: new users learn the main tasks by trying the real controls on sample data, and can
//      read what happens to their data without leaving the app. The search filters the
//      tutorials and the questions on the client. Asking the bot is a background run: progress is shown,
//      a failure keeps the question and offers Retry beside it. Answers are shown as plain
//      text, never as markup.
// Used by: src/app/(app)/help/page.tsx.

"use client";

import { Accordion, Button, Group, Skeleton, Text, Textarea, TextInput } from "@mantine/core";
import { IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ErrorAlert, Icon, PageHeader, Prose, RunProgress, UntrustedText } from "@/components";
import { draftKey, useDraftAutosave, useStartRun, useTrackedRun, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { removeStored, useStoredValue, writeStored } from "@/lib/browser-storage";

import {
  askHelp,
  fetchHelpInfo,
  helpKeys,
  helpSubject,
  historyFor,
  parseConversation,
  withAnswer,
  type HelpConversation,
  type HelpInfo,
  type HelpResult,
} from "./api";
import { FAQ, PRIVACY } from "./content";
import classes from "./help.module.css";
import { TutorialList, TutorialPlayer, useTutorialProgress } from "./TutorialPlayer";
import {
  matchesQuery,
  searchTutorials,
  tutorialById,
  TUTORIALS,
  type TutorialId,
} from "./tutorials";

const MIN_QUESTION_CHARS = 2;

function HelpBot({ info }: { info: HelpInfo }) {
  const user = useUser();
  const [question, setQuestion] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const asked = useRef("");

  const storageKey = draftKey({ userId: user.id, resource: "help:conversation", revision: 1 });
  const stored = useStoredValue("local", storageKey);
  const conversation = parseConversation(stored);
  // What the callbacks below read: always the conversation as it is stored now.
  const latest = useRef<HelpConversation>(conversation);
  useEffect(() => {
    latest.current = conversation;
  });
  const save = (next: HelpConversation): void => {
    latest.current = next;
    writeStored("local", storageKey, JSON.stringify(next));
  };

  const draft = useDraftAutosave<string>(
    draftKey({ userId: user.id, resource: "help:question", revision: "new" }),
    question,
    { onRestore: (text) => setQuestion(text) },
  );

  const tracked = useTrackedRun<HelpResult>(helpSubject(user.id));
  const starter = useStartRun<string, HelpResult>({
    start: (text, context) =>
      askHelp(text, historyFor(latest.current, info.history_turns), context),
    onStarted: (run) => {
      tracked.track(run);
      save({ ...latest.current, pending: { runId: run.id, question: asked.current } });
      setQuestion("");
      draft.clear();
    },
    onError: (error) => {
      if (error.fields.question) setProblem(error.fields.question);
    },
  });

  // The pending question's run delivered its answer: move it into the conversation.
  const run = tracked.run;
  const pending = conversation.pending;
  useEffect(() => {
    if (!run || run.status !== "succeeded") return;
    const current = latest.current;
    if (current.pending?.runId !== run.id) return;
    const next = withAnswer(current, run.id, run.result);
    latest.current = next;
    writeStored("local", storageKey, JSON.stringify(next));
  }, [run, storageKey]);

  const ask = (text: string): void => {
    asked.current = text;
    starter.start(text);
  };

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    const text = question.trim();
    if (text.length < MIN_QUESTION_CHARS) {
      setProblem("Type your question first.");
      return;
    }
    if (text.length > info.max_chars) {
      setProblem(
        `Your question is too long (at most ${info.max_chars.toLocaleString("en")} characters).`,
      );
      return;
    }
    setProblem(null);
    ask(text);
  };

  const pendingRun = run && pending && pending.runId === run.id ? run : null;
  const busy = starter.isStarting || tracked.isActive;

  return (
    <div className={classes.bot}>
      {!info.available ? (
        <Text size="sm" role="note" data-testid="help-unavailable">
          The help bot needs an AI model, which this server doesn&apos;t have set up. The steps and
          the questions below still apply.
        </Text>
      ) : null}

      {conversation.exchanges.length > 0 ? (
        <ol className={classes.exchanges} aria-label="Your questions and the answers">
          {conversation.exchanges.map((exchange) => (
            <li key={exchange.runId} className={classes.exchange} data-testid="help-exchange">
              <p className={classes.question}>
                <span className={classes.speaker}>You asked: </span>
                {exchange.question}
              </p>
              <UntrustedText text={exchange.answer} as="div" className={classes.answer} />
              {exchange.sections.length > 0 ? (
                <p className={classes.sources}>
                  From the user guide: {exchange.sections.join(" · ")}
                </p>
              ) : null}
              {!exchange.coveredByGuide ? (
                <p className={classes.sources}>The user guide does not cover this question.</p>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}

      {pending ? (
        <div className={classes.exchange} data-testid="help-pending">
          <p className={classes.question}>
            <span className={classes.speaker}>You asked: </span>
            {pending.question}
          </p>
          <RunProgress
            run={pendingRun}
            title="Looking it up"
            pollError={tracked.pollError}
            onRetry={() => ask(pending.question)}
            retrying={starter.isStarting}
            hideWhenSucceeded
            headingLevel={3}
          />
          {!pendingRun && !busy ? (
            <Text size="sm" role="status">
              This question got no answer.
            </Text>
          ) : null}
          {!busy && pendingRun?.status !== "succeeded" ? (
            <Group gap="xs">
              {!pendingRun ? (
                <Button variant="default" size="compact-sm" onClick={() => ask(pending.question)}>
                  Ask again
                </Button>
              ) : null}
              <Button
                variant="subtle"
                size="compact-sm"
                onClick={() => {
                  tracked.clear();
                  save({ ...latest.current, pending: null });
                }}
              >
                Drop this question
              </Button>
            </Group>
          ) : null}
        </div>
      ) : null}

      <form onSubmit={submit} noValidate aria-label="Ask the help bot">
        <Textarea
          label="Your question about using Job-Copilot"
          description="E.g. “How do I undo a learned writing rule?” Questions about your own jobs and experience belong in the copilot chat."
          value={question}
          onChange={(event) => {
            setQuestion(event.currentTarget.value);
            setProblem(null);
          }}
          error={problem}
          autosize
          minRows={2}
          maxRows={8}
          maxLength={info.max_chars}
          disabled={!info.available}
        />
        <ErrorAlert
          error={starter.error && !starter.error.fields.question ? starter.error : null}
          title="The question was not sent"
        />
        <Group gap="xs" mt="sm" wrap="wrap">
          <Button type="submit" loading={starter.isStarting} disabled={!info.available || busy}>
            Ask
          </Button>
          {conversation.exchanges.length > 0 && !busy ? (
            <Button
              variant="subtle"
              onClick={() => {
                tracked.clear();
                removeStored("local", storageKey);
                latest.current = { exchanges: [], pending: null };
              }}
            >
              Clear the conversation
            </Button>
          ) : null}
        </Group>
      </form>
      <Text size="xs" c="dimmed">
        Answers come from the user guide only
        {info.history_turns > 0
          ? `, taking your last ${info.history_turns} questions into account`
          : ""}
        . The conversation is kept in this browser, not on the server.
      </Text>
    </div>
  );
}

export function HelpView() {
  const info = useQuery<HelpInfo, ApiError>({
    queryKey: helpKeys.info,
    queryFn: ({ signal }) => fetchHelpInfo(signal),
    staleTime: 5 * 60_000,
  });
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<TutorialId>(TUTORIALS[0]!.id);
  const [progress, setProgress] = useTutorialProgress();
  const tutorials = searchTutorials(query);
  const faq = FAQ.filter((item) => matchesQuery(item.question, query));
  // The search narrows the list; the player follows it unless the open tutorial still matches.
  const selected =
    tutorials.find((tutorial) => tutorial.id === picked) ?? tutorials[0] ?? tutorialById(picked)!;

  return (
    <div className={classes.page}>
      <PageHeader
        title="Help"
        action={
          <TextInput
            type="search"
            className={classes.search}
            placeholder="Search guides…"
            aria-label="Search guides"
            leftSection={<Icon icon={IconSearch} size={20} />}
            value={query}
            onChange={(event) => setQuery(event.currentTarget.value)}
          />
        }
      />
      {query.trim() ? (
        <p className={classes.searchResult} role="status">
          {tutorials.length + faq.length === 0
            ? `No guide or question matches “${query.trim()}”.`
            : `${tutorials.length} ${tutorials.length === 1 ? "tutorial" : "tutorials"} and ${faq.length} ${faq.length === 1 ? "question" : "questions"} match.`}
        </p>
      ) : null}

      <div className={classes.tutorials}>
        <TutorialList
          tutorials={tutorials}
          selected={selected.id}
          progress={progress}
          onSelect={setPicked}
        />
        <TutorialPlayer tutorial={selected} progress={progress} onProgress={setProgress} />
      </div>

      <div className={classes.more}>
        <div className={classes.moreColumn}>
          <section className={classes.panel} aria-labelledby="help-faq-title">
            <h2 id="help-faq-title" className={classes.panelTitle}>
              Common questions
            </h2>
            {faq.length ? (
              <Accordion variant="separated" chevronPosition="right" order={3}>
                {faq.map((item) => (
                  <Accordion.Item key={item.question} value={item.question}>
                    <Accordion.Control>{item.question}</Accordion.Control>
                    <Accordion.Panel>
                      <Prose>
                        <p className={classes.faqAnswer}>{item.answer}</p>
                      </Prose>
                    </Accordion.Panel>
                  </Accordion.Item>
                ))}
              </Accordion>
            ) : (
              <p className={classes.muted}>No question matches your search.</p>
            )}
          </section>

          <section className={classes.panel} aria-labelledby="help-privacy-title">
            <h2 id="help-privacy-title" className={classes.panelTitle}>
              Your data
            </h2>
            <Prose>
              <ul className={classes.privacy}>
                {PRIVACY.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
              <p>
                <Link href="/memory">See what is stored about you</Link>
              </p>
            </Prose>
          </section>
        </div>

        <section className={classes.panel} aria-labelledby="help-bot-title">
          <h2 id="help-bot-title" className={classes.panelTitle}>
            Ask the help bot
          </h2>
          <ErrorAlert
            error={info.error}
            title="Couldn't load the help bot"
            onRetry={() => void info.refetch()}
            retrying={info.isFetching}
          />
          {info.isPending ? (
            <Skeleton height={120} role="status" aria-label="Loading the help bot" />
          ) : null}
          {info.data ? <HelpBot info={info.data} /> : null}
          {info.data && info.data.sections.length > 0 ? (
            <details className={classes.guide}>
              <summary>What the user guide covers</summary>
              <ul>
                {info.data.sections.map((section) => (
                  <li key={section}>{section}</li>
                ))}
              </ul>
            </details>
          ) : null}
        </section>
      </div>
    </div>
  );
}
