// What: the help page: how the app works in four steps, a help bot that answers from the user
//       guide, the FAQ and the privacy note.
// Why: new users need the flow (fit → claims → drafts → interview) and what happens to their
//      data without leaving the app. Asking the bot is a background run: progress is shown,
//      a failure keeps the question and offers Retry beside it. Answers are shown as plain
//      text, never as markup.
// Used by: src/app/(app)/help/page.tsx.

"use client";

import { Accordion, Button, Group, Skeleton, Text, Textarea, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ErrorAlert, PageHeader, Prose, RunProgress, UntrustedText } from "@/components";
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
import { FAQ, HOW_IT_WORKS, PRIVACY } from "./content";
import classes from "./help.module.css";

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
        . The guide was written for the earlier version of the app, so a page or button may be named
        differently here. The conversation is kept in this browser, not on the server.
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

  return (
    <>
      <PageHeader
        title="Help"
        description="How Job-Copilot works, answers to common questions, and what happens to your data."
      />

      <section className={classes.section} aria-labelledby="help-steps-title">
        <Title order={2} size="h3" id="help-steps-title" className={classes.sectionTitle}>
          How it works
        </Title>
        <ol className={classes.steps}>
          {HOW_IT_WORKS.map((step, index) => (
            <li key={step.title} className={classes.step}>
              <span className={classes.stepNumber} aria-hidden="true">
                {index + 1}
              </span>
              <div>
                <Title order={3} size="h5" className={classes.stepTitle}>
                  {step.title}
                </Title>
                <p className={classes.stepText}>{step.text}</p>
                <Link href={step.href} aria-label={`${step.linkLabel}: ${step.title}`}>
                  {step.linkLabel}
                </Link>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className={classes.section} aria-labelledby="help-bot-title">
        <Title order={2} size="h3" id="help-bot-title" className={classes.sectionTitle}>
          Ask the help bot
        </Title>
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

      <section className={classes.section} aria-labelledby="help-faq-title">
        <Title order={2} size="h3" id="help-faq-title" className={classes.sectionTitle}>
          Common questions
        </Title>
        <Accordion variant="separated" chevronPosition="right" order={3}>
          {FAQ.map((item) => (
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
      </section>

      <section className={classes.section} aria-labelledby="help-privacy-title">
        <Title order={2} size="h3" id="help-privacy-title" className={classes.sectionTitle}>
          Your data
        </Title>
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
    </>
  );
}
