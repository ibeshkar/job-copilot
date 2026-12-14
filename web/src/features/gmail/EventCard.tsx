// What: the open Inbox update. For a message: who sent it and when, "Open in Gmail ↗", the
//       subject, what the rules detected (type and matched phrases), and the application it
//       changed (stage from → to, the interview time to confirm, View application, Undo
//       change), or the review decision it waits for. For a job-alert email: how many
//       listings it brought and a link to exactly those in Find jobs.
// Why: the Inbox explains every board change with its evidence, and never shows email text:
//      no body, snippet or excerpt is stored, so there is none to show (docs/GMAIL.md).
// Used by: InboxView.tsx.

"use client";

import { Button } from "@mantine/core";
import { IconCalendarEvent, IconInfoCircle } from "@tabler/icons-react";
import { useState } from "react";

import {
  CompanyLogo,
  ConfirmDialog,
  ErrorAlert,
  ExternalLink,
  Icon,
  LinkButton,
  StatusBadge,
  UntrustedText,
} from "@/components";

import { cardHref, cardName, plainText, stageLabel } from "./format";
import {
  alertListingsHref,
  detailTime,
  formatInterviewTime,
  gmailSearchUrl,
  gmailThreadUrl,
  signalParts,
  updateLogoDomain,
  updateName,
} from "./inbox";
import classes from "./inbox.module.css";
import { useInterviewDecision, useUndoMove } from "./queries";
import { ReviewItem, type ReviewOutcome } from "./ReviewQueue";
import { Stage, StageChange } from "./StageChange";
import { StateChip } from "./UpdateRow";
import type { GmailUpdate, JobCard } from "./types";

export interface EventCardProps {
  update: GmailUpdate;
  /** The connected Gmail address ("Open in Gmail"); null for the demo mailbox. */
  gmailAccount: string | null;
  /** Every card on the board, for linking a message under review to another card. */
  cards: readonly JobCard[];
  /** Something was decided here (undo, review, interview time): the page says what. */
  onOutcome: (outcome: ReviewOutcome) => void;
  now: Date;
}

function OpenInGmail({ update, account }: { update: GmailUpdate; account: string | null }) {
  const message = update.message;
  if (update.data_origin === "fixture" || !account) {
    return (
      <p className={classes.demoNote} data-testid="inbox-open-in-gmail">
        {update.data_origin === "fixture" ? "Sample message, not in Gmail" : null}
      </p>
    );
  }
  const href =
    gmailThreadUrl(account, message?.thread_id) ?? gmailSearchUrl(account, message?.subject);
  if (!href) return null;
  return (
    <ExternalLink href={href} className={classes.openInGmail}>
      Open in Gmail
    </ExternalLink>
  );
}

function Detected({ update }: { update: GmailUpdate }) {
  const signals = update.message?.signals ?? [];
  return (
    <section className={classes.section} aria-labelledby={`detected-${update.id}`}>
      <h3 className={classes.sectionTitle} id={`detected-${update.id}`}>
        What we detected
      </h3>
      <ul className={classes.detected} data-testid="inbox-detected">
        <li>
          <StateChip state={update.state} />
        </li>
        <li className={classes.phrase} data-kind="type">
          <UntrustedText as="span" text={update.detected_type} preserveLineBreaks={false} />
        </li>
        {signals.map((signal, index) => {
          const { where, phrase } = signalParts(signal);
          return (
            <li
              key={`${index}-${signal}`}
              className={classes.phrase}
              title={where ? `Matched in the ${where}` : undefined}
            >
              {where ? <span className={classes.phraseWhere}>{where}: </span> : null}
              <UntrustedText as="span" text={phrase} preserveLineBreaks={false} />
            </li>
          );
        })}
      </ul>
      <p className={classes.note}>
        Found by fixed rules in the subject and the words of the email; the email itself is not
        kept.
      </p>
    </section>
  );
}

interface ApplicationProps {
  update: GmailUpdate;
  onOutcome: (outcome: ReviewOutcome) => void;
}

function Application({ update, onOutcome }: ApplicationProps) {
  const job = update.job;
  const message = update.message;
  const move = message?.move ?? null;
  const interview = message?.interview ?? null;
  const undo = useUndoMove();
  const decide = useInterviewDecision();
  const [confirmUndo, setConfirmUndo] = useState(false);
  if (!job || !message) return null;

  const name = cardName(job.title, job.company);
  const title = update.state === "linked" ? "Linked application" : "Application updated";

  const runUndo = (): void => {
    if (!move) return;
    undo.mutate(move.event_id, {
      onSuccess: (result) => {
        setConfirmUndo(false);
        onOutcome({
          tone: "green",
          text: `The change was undone: the card is back at ${stageLabel(result.to_status)}.`,
        });
      },
    });
  };
  const decideTime = (confirm: boolean): void => {
    decide.mutate(
      { evidenceId: message.id, confirm },
      {
        onSuccess: (result) =>
          onOutcome({ tone: confirm ? "green" : "neutral", text: result.message }),
      },
    );
  };

  return (
    <section className={classes.application} aria-labelledby={`application-${update.id}`}>
      <h3 className={classes.applicationHead} id={`application-${update.id}`}>
        <Icon icon={IconInfoCircle} size={20} />
        {title}
      </h3>
      <div className={classes.applicationBody}>
        <div className={classes.job}>
          <div className={classes.jobName}>
            <CompanyLogo name={job.company} domain={job.company_domain} size={40} />
            <div>
              <p className={classes.jobTitle}>
                <UntrustedText as="span" text={job.title} preserveLineBreaks={false} />
              </p>
              <p className={classes.jobCompany}>
                at <UntrustedText as="span" text={job.company} preserveLineBreaks={false} />
              </p>
            </div>
          </div>
          {move ? (
            <StageChange from={move.from_status} to={move.to_status} undone={move.undone} />
          ) : (
            <Stage status={job.status} />
          )}
        </div>

        {move?.undone ? (
          <p className={classes.note} data-testid="inbox-undone">
            The change was undone; the card is at {stageLabel(job.status)}. The same email will not
            move it again.
          </p>
        ) : null}
        {!move && message.outcome_reason ? (
          <p className={classes.note}>
            <UntrustedText as="span" text={message.outcome_reason} preserveLineBreaks={false} />
          </p>
        ) : null}

        {interview && interview.state !== "dismissed" ? (
          <div className={classes.when} data-testid="inbox-interview" data-state={interview.state}>
            <Icon icon={IconCalendarEvent} size={20} />
            <span>
              {interview.state === "proposed" ? (
                <span className={classes.whenLabel}>Interview time in the email: </span>
              ) : (
                <span className={classes.whenLabel}>Interview: </span>
              )}
              <time dateTime={interview.at}>
                {formatInterviewTime(interview.at, interview.timezone)}
              </time>
            </span>
            {interview.state === "proposed" ? (
              <span className={classes.actions}>
                <Button
                  size="xs"
                  variant="default"
                  onClick={() => decideTime(true)}
                  aria-label="Confirm the interview time: it becomes the application's next action"
                  loading={decide.isPending && decide.variables?.confirm === true}
                  disabled={decide.isPending}
                >
                  Confirm time
                </Button>
                <Button
                  size="xs"
                  variant="subtle"
                  onClick={() => decideTime(false)}
                  aria-label="Dismiss the interview time"
                  loading={decide.isPending && decide.variables?.confirm === false}
                  disabled={decide.isPending}
                >
                  Dismiss
                </Button>
              </span>
            ) : (
              <span className={classes.whenLabel}>The application&apos;s next action</span>
            )}
          </div>
        ) : null}
        <ErrorAlert error={decide.error} title="Couldn't save the interview time" />

        <div className={classes.actions}>
          <LinkButton href={cardHref(job.id)}>View application</LinkButton>
          {move?.can_undo ? (
            <Button
              variant="default"
              onClick={() => setConfirmUndo(true)}
              aria-label={`Undo change: ${name} back to ${stageLabel(move.from_status)}`}
            >
              Undo change
            </Button>
          ) : null}
        </div>
      </div>

      <ConfirmDialog
        opened={confirmUndo}
        onClose={() => setConfirmUndo(false)}
        onConfirm={runUndo}
        title="Undo this change?"
        confirmLabel="Undo change"
        loading={undo.isPending}
        error={undo.error}
      >
        {move ? (
          <>
            <UntrustedText as="span" text={name} preserveLineBreaks={false} /> goes back from{" "}
            {stageLabel(move.to_status)} to {stageLabel(move.from_status)}. This counts as your own
            correction: the same email will not move the card again.
          </>
        ) : null}
      </ConfirmDialog>
    </section>
  );
}

function AlertDetail({ update }: { update: GmailUpdate }) {
  const alert = update.alert;
  if (!alert) return null;
  const count = alert.listing_count;
  return (
    <section className={classes.section} aria-labelledby={`alert-${update.id}`}>
      <h3 className={classes.sectionTitle} id={`alert-${update.id}`}>
        Imported {count} {count === 1 ? "listing" : "listings"}
      </h3>
      <p className={classes.note}>
        {alert.created} new, {alert.updated} already known and updated
        {alert.skipped ? `, ${alert.skipped} left out (not a job, or no link)` : ""}. Job-alert
        listings go to Find jobs, never straight to your board.
      </p>
      <div className={classes.actions}>
        <LinkButton href={alertListingsHref(update)}>Show them in Find jobs</LinkButton>
      </div>
    </section>
  );
}

export function EventCard({ update, gmailAccount, cards, onOutcome, now }: EventCardProps) {
  const message = update.message;
  const sender = message
    ? plainText(message.sender_name, 80) || plainText(message.sender_domain, 80)
    : `${plainText(update.alert?.portal_label, 40)} job alerts`;
  const subject = message
    ? message.subject
    : `${plainText(update.alert?.portal_label, 40)} job alert`;

  return (
    <article
      className={classes.event}
      data-testid="inbox-event"
      data-update-id={update.id}
      aria-labelledby={`subject-${update.id}`}
    >
      <header className={classes.eventHead}>
        <CompanyLogo name={updateName(update)} domain={updateLogoDomain(update)} size={48} />
        <div className={classes.sender}>
          <p className={classes.senderName}>
            <UntrustedText as="span" text={sender} preserveLineBreaks={false} />
          </p>
          <p className={classes.senderMeta}>
            {message?.direction === "sent" ? "You sent it · " : null}
            <time dateTime={update.date}>{detailTime(update.date, now)}</time>
            {message?.sender_domain && message.sender_name ? (
              <>
                {" · "}
                <UntrustedText as="span" text={message.sender_domain} preserveLineBreaks={false} />
              </>
            ) : null}
          </p>
        </div>
        <OpenInGmail update={update} account={gmailAccount} />
      </header>

      <div className={classes.section}>
        <h2 className={classes.subject} id={`subject-${update.id}`}>
          <UntrustedText
            as="span"
            text={subject}
            preserveLineBreaks={false}
            fallback="(no subject)"
          />
        </h2>
        {update.data_origin === "fixture" ? (
          <span>
            <StatusBadge kind="origin" value="fixture" size="sm" />
          </span>
        ) : null}
      </div>

      {message ? <Detected update={update} /> : null}

      {update.kind === "alert" ? <AlertDetail update={update} /> : null}

      {update.review && update.review.status === "open" ? (
        <ReviewItem
          item={update.review}
          cards={cards}
          onResolved={onOutcome}
          embedded
          key={update.review.id}
        />
      ) : null}

      {update.state === "dismissed" && message ? (
        <p className={classes.note}>
          {message.outcome_reason ? (
            <UntrustedText as="span" text={message.outcome_reason} preserveLineBreaks={false} />
          ) : (
            "You dismissed this message. It is linked to no application."
          )}
        </p>
      ) : null}

      {update.job && update.state !== "needs_review" ? (
        <Application update={update} onOutcome={onOutcome} />
      ) : null}
    </article>
  );
}
