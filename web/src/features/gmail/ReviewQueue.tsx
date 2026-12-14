// What: the review queue: messages that could not be applied automatically, each with its
//       evidence, the reason it is uncertain, and three ways out — link it to a card (one of
//       the suggested cards or any other), create a new card for it, or dismiss it.
// Why: an uncertain match never changes the board by itself. The user decides, and a
//      resolved message leaves the queue.
// Used by: GmailView.tsx (the queue), EventCard.tsx (one item, in the Inbox).

"use client";

import { Button, NativeSelect, Radio, Skeleton, TextInput, Title } from "@mantine/core";
import { useState } from "react";

import { CompanyLogo, ErrorAlert, StatusBadge, UntrustedText } from "@/components";

import { cardName, plainText, stageLabel } from "./format";
import classes from "./gmail.module.css";
import { EvidenceFacts, MessageSummary } from "./MessageFacts";
import { Notice } from "./Notice";
import { useAcceptReview, useBoardCards, useRejectReview, useReviewQueue } from "./queries";
import { Stage } from "./StageChange";
import { cardsById } from "./timeline";
import type { GmailReviewItem, JobCard } from "./types";

const OTHER = "other";
const NEW = "new";

export interface ReviewOutcome {
  tone: "green" | "neutral";
  text: string;
}

export interface ReviewItemProps {
  item: GmailReviewItem;
  /** Every card on the board, to pick one that was not suggested. */
  cards: readonly JobCard[];
  onResolved: (outcome: ReviewOutcome) => void;
  /** Inside the Inbox's event card: the message is described there already, so only the
   *  reason and the decision show, as a section instead of a list item. */
  embedded?: boolean;
}

export function ReviewItem({ item, cards, onResolved, embedded = false }: ReviewItemProps) {
  const { message } = item;
  const [choice, setChoice] = useState<string>("");
  const [otherJobId, setOtherJobId] = useState<string>("");
  const [title, setTitle] = useState<string>(message.role ?? "");
  const [company, setCompany] = useState<string>(message.employer ?? "");

  const accept = useAcceptReview();
  const reject = useRejectReview();
  const busy = accept.isPending || reject.isPending;

  const suggested = new Set(item.candidates.map((candidate) => candidate.job_id));
  const otherCards = cards.filter((card) => !suggested.has(card.id));
  // The subject names the message in button labels ("Dismiss message: <subject>").
  const subject = plainText(message.subject, 120) || "no subject";

  const chosenJobId = choice.startsWith("job:")
    ? Number(choice.slice(4))
    : choice === OTHER && otherJobId
      ? Number(otherJobId)
      : null;
  const canConfirm =
    chosenJobId !== null || (choice === NEW && title.trim() !== "" && company.trim() !== "");

  const confirm = (): void => {
    if (!canConfirm || busy) return;
    reject.reset();
    if (choice === NEW) {
      accept.mutate(
        { kind: "create", itemId: item.id, title: title.trim(), company: company.trim() },
        {
          onSuccess: (result) =>
            onResolved({ tone: "green", text: `A new card was created. ${result.message}` }),
        },
      );
      return;
    }
    if (chosenJobId === null) return;
    accept.mutate(
      { kind: "link", itemId: item.id, jobId: chosenJobId },
      {
        onSuccess: (result) =>
          onResolved({ tone: "green", text: `The message was linked. ${result.message}` }),
      },
    );
  };

  const dismiss = (): void => {
    if (busy) return;
    accept.reset();
    reject.mutate(item.id, {
      onSuccess: () =>
        onResolved({
          tone: "neutral",
          text: "The message was dismissed. It is linked to no card and will not be asked about again.",
        }),
    });
  };

  const Root = embedded ? "section" : "li";
  return (
    <Root
      className={embedded ? classes.embeddedItem : classes.item}
      data-testid="gmail-review-item"
      data-message-id={message.message_id}
      aria-label={embedded ? "Your decision" : undefined}
    >
      {embedded ? null : (
        <>
          <div className={classes.itemHead}>
            <div className={classes.itemLead}>
              <CompanyLogo name={message.employer} domain={message.company_domain} />
              <Title order={3} size="h5" className={classes.itemTitle}>
                <UntrustedText
                  as="span"
                  text={[message.kind_label, message.employer].filter(Boolean).join(" · ")}
                  preserveLineBreaks={false}
                />
              </Title>
            </div>
            <StatusBadge kind="origin" value={message.data_origin} size="sm" />
          </div>
          <MessageSummary message={message} />
        </>
      )}
      <dl className={classes.detail}>
        <dt>Why it needs you</dt>
        <dd data-testid="gmail-review-reason">
          <UntrustedText as="span" text={item.reason} preserveLineBreaks={false} />
        </dd>
        {item.proposed_status ? (
          <>
            <dt>Would confirm</dt>
            <dd>
              <Stage status={item.proposed_status} />
            </dd>
          </>
        ) : null}
      </dl>
      <EvidenceFacts
        signals={embedded ? [] : message.signals}
        reqId={message.req_id}
        employer={embedded ? null : message.employer}
        role={embedded ? null : message.role}
      />

      <div className={classes.decision}>
        <Radio.Group
          label="Which card does this message belong to?"
          value={choice}
          onChange={setChoice}
          name={`gmail-review-${item.id}`}
        >
          <div className={classes.group}>
            {item.candidates.map((candidate) => (
              <Radio
                key={candidate.job_id}
                value={`job:${candidate.job_id}`}
                disabled={busy}
                label={cardName(candidate.title, candidate.company)}
                description={`${stageLabel(candidate.status)} · ${plainText(candidate.reasons.join(", ")) || "possible match"}`}
              />
            ))}
            {otherCards.length > 0 ? (
              <Radio value={OTHER} disabled={busy} label="Another card on the board" />
            ) : null}
            {item.can_create_card ? (
              <Radio value={NEW} disabled={busy} label="None yet: create a new card" />
            ) : null}
          </div>
        </Radio.Group>

        {choice === OTHER ? (
          <div className={classes.inset}>
            <NativeSelect
              label="Card"
              value={otherJobId}
              onChange={(event) => setOtherJobId(event.currentTarget.value)}
              disabled={busy}
              data={[
                { value: "", label: "Choose a card" },
                ...otherCards.map((card) => ({
                  value: String(card.id),
                  label: `${cardName(card.title, card.company)} (${stageLabel(card.status)})`,
                })),
              ]}
            />
          </div>
        ) : null}
        {choice === NEW ? (
          <div className={classes.inset}>
            <TextInput
              label="Job title"
              value={title}
              onChange={(event) => setTitle(event.currentTarget.value)}
              maxLength={200}
              disabled={busy}
              error={accept.error?.fields.title}
            />
            <TextInput
              label="Company"
              value={company}
              onChange={(event) => setCompany(event.currentTarget.value)}
              maxLength={200}
              disabled={busy}
              error={accept.error?.fields.company}
            />
          </div>
        ) : null}

        <div className={classes.actions}>
          <Button
            variant="default"
            onClick={confirm}
            disabled={!canConfirm || reject.isPending}
            loading={accept.isPending}
            aria-label={`${choice === NEW ? "Create card and link message" : "Link message to card"}: ${subject}`}
          >
            {choice === NEW ? "Create card and link message" : "Link message to card"}
          </Button>
          <Button
            variant="subtle"
            onClick={dismiss}
            disabled={accept.isPending}
            loading={reject.isPending}
            aria-label={`Dismiss message: ${subject}`}
          >
            Dismiss message
          </Button>
          {!canConfirm ? <p className={classes.muted}>Choose a card to link the message.</p> : null}
        </div>
        <ErrorAlert error={accept.error ?? reject.error} title="Couldn't save your decision" />
      </div>
    </Root>
  );
}

export interface ReviewQueueProps {
  /** False while no mailbox data can exist (nothing is requested then). */
  enabled?: boolean;
}

export function ReviewQueue({ enabled = true }: ReviewQueueProps) {
  const queue = useReviewQueue(enabled);
  const board = useBoardCards(enabled);
  const [outcome, setOutcome] = useState<ReviewOutcome | null>(null);

  const cards = [...cardsById(board.data?.columns).values()];
  const items = queue.data?.items ?? [];
  const count = queue.data?.open_count ?? items.length;

  return (
    <section className={classes.section} aria-labelledby="gmail-review-title" id="review">
      <div className={classes.sectionHeader}>
        <Title order={2} size="h3" id="gmail-review-title" className={classes.sectionTitle}>
          Review queue
        </Title>
        {queue.data ? (
          <span className={classes.muted} data-testid="gmail-review-count">
            {count} waiting
          </span>
        ) : null}
      </div>
      <p className={classes.lead}>
        Messages that could belong to more than one card, or whose wording is unclear. Nothing on
        the board changes until you decide.
      </p>

      {outcome ? (
        <Notice tone={outcome.tone} role="status" testId="gmail-review-outcome">
          <p>{outcome.text}</p>
        </Notice>
      ) : null}

      {queue.isPending ? (
        <div role="status" aria-label="Loading the review queue">
          <Skeleton height={72} />
        </div>
      ) : queue.error ? (
        <ErrorAlert
          error={queue.error}
          title="Couldn't load the review queue"
          onRetry={() => void queue.refetch()}
          retrying={queue.isFetching}
        />
      ) : items.length === 0 ? (
        <p className={classes.plain} data-testid="gmail-review-empty">
          Nothing is waiting for a decision.
        </p>
      ) : (
        <ul className={classes.list} aria-label="Messages to review">
          {items.map((item) => (
            <ReviewItem key={item.id} item={item} cards={cards} onResolved={setOutcome} />
          ))}
        </ul>
      )}
    </section>
  );
}
