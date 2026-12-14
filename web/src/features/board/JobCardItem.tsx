// What: one card on the board: the employer (logo slot and name) with the "…" menu, the role,
//       where the job is (place · work mode), what waits for the user (review, fit, next step),
//       and at the bottom when the card got to its stage — or, for an interview with a planned
//       date, that date and time in a tinted row; for an offer, "Offer received".
// Why: the anatomy of the Applications mockup (docs/design/reference/01-applications-board.png)
//      with the app's real data. Moving works through the "…" menu (keyboard, touch) and by
//      dragging (wide screens). A click on the card's body opens its details beside the board;
//      the title is a link to the job's page. A small Gmail mark says a move came from Gmail.
// Used by: BoardColumns.tsx, BoardView.tsx (one stage at a time on narrow screens).

"use client";

import { VisuallyHidden } from "@mantine/core";
import {
  IconBrandGmail,
  IconCalendar,
  IconCalendarEvent,
  IconCheck,
  IconFlag,
  IconMapPin,
} from "@tabler/icons-react";
import Link from "next/link";
import type { DragEvent, MouseEvent } from "react";

import { CompanyLogo, Icon, StageChip, StatusBadge } from "@/components";
import { workflowStateForStage, type BoardStage } from "@/theme";

import type { JobCard } from "./api";
import {
  dateLine,
  dueLine,
  employerLabel,
  fitLabel,
  fitTone,
  stageOf,
  whereLabel,
} from "./board-model";
import classes from "./board.module.css";
import { CardMenu } from "./CardMenu";

export const DRAG_TYPE = "application/x-jobcopilot-card";

export interface JobCardItemProps {
  card: JobCard;
  onMove: (card: JobCard, to: BoardStage) => void;
  onDetails: (card: JobCard) => void;
  /** True while this card's move request is in flight. */
  moving?: boolean;
  /** Allow dragging the card to another column (wide screens). */
  draggable?: boolean;
  /** True while this card's details are open beside the board. */
  selected?: boolean;
  headingLevel?: 3 | 4;
  /** Help's practice mode: sample data, so the title is plain text and there is no job page. */
  practice?: boolean;
}

/** The small Gmail mark: this card's stage was set by Gmail tracking. */
export function GmailMark() {
  return (
    <span className={classes.gmailMark} role="img" aria-label="Moved by Gmail tracking">
      <Icon icon={IconBrandGmail} size={16} />
    </span>
  );
}

/** Clicks on a link, button or menu inside the card do their own thing. */
function fromControl(event: MouseEvent<HTMLElement>): boolean {
  const target = event.target as HTMLElement;
  return Boolean(target.closest("a, button, input, [role='menuitem'], [role='menu']"));
}

export function JobCardItem({
  card,
  onMove,
  onDetails,
  moving = false,
  draggable = false,
  selected = false,
  headingLevel = 3,
  practice = false,
}: JobCardItemProps) {
  const Heading = `h${headingLevel}` as "h3" | "h4";
  const titleId = `job-card-${card.id}-title`;
  const stage = stageOf(card);
  const fit = fitLabel(card);
  const workflow = workflowStateForStage(card.stage);
  const where = whereLabel(card);
  const due = dueLine(card);
  const since = dateLine(card);
  const fromGmail = card.status_source === "gmail";
  // An interview with a planned date shows that date instead of the date line.
  const interviewDue = stage === "interview" && due !== null ? due : null;
  const otherDue = interviewDue === null ? due : null;
  // A next step without a date is still worth showing.
  const undatedStep = due === null ? card.next_action?.trim() || null : null;

  const onDragStart = (event: DragEvent<HTMLElement>): void => {
    event.dataTransfer.setData(DRAG_TYPE, String(card.id));
    event.dataTransfer.effectAllowed = "move";
  };

  return (
    <article
      className={classes.card}
      aria-labelledby={titleId}
      data-testid="job-card"
      data-job-id={card.id}
      data-stage={stage}
      data-selected={selected || undefined}
      draggable={draggable || undefined}
      onDragStart={draggable ? onDragStart : undefined}
      onClick={(event) => {
        if (!fromControl(event)) onDetails(card);
      }}
    >
      <div className={classes.cardTop}>
        <CompanyLogo name={card.company_known ? card.company : null} domain={card.company_domain} />
        <p className={classes.company} data-unknown={!card.company_known || undefined}>
          {employerLabel(card)}
        </p>
        <CardMenu
          card={card}
          onMove={onMove}
          onDetails={onDetails}
          moving={moving}
          withJobPage={!practice}
        />
      </div>

      <Heading className={classes.cardTitle} id={titleId}>
        {practice ? card.title : <Link href={`/board/${card.id}`}>{card.title}</Link>}
      </Heading>

      {where ? (
        <p className={classes.meta}>
          <Icon icon={IconMapPin} size={16} className={classes.metaIcon} />
          <span>{where}</span>
        </p>
      ) : null}

      {fit || (workflow && workflow !== "done") ? (
        <div className={classes.badges}>
          {workflow && workflow !== "done" ? (
            <StatusBadge kind="workflow" value={workflow} size="sm" />
          ) : null}
          {fit ? (
            <span className={classes.fit} data-tone={fitTone(card)}>
              {fit}
            </span>
          ) : null}
        </div>
      ) : null}

      {otherDue ? (
        <p className={classes.meta} data-overdue={otherDue.overdue || undefined}>
          <Icon icon={IconFlag} size={16} className={classes.metaIcon} />
          <span>
            Next: {otherDue.action ?? "next step"} · {otherDue.overdue ? "was due" : "due"}{" "}
            <time dateTime={otherDue.dateTime}>{otherDue.when}</time>
          </span>
        </p>
      ) : null}

      {undatedStep ? (
        <p className={classes.meta}>
          <Icon icon={IconFlag} size={16} className={classes.metaIcon} />
          <span>Next: {undatedStep}</span>
        </p>
      ) : null}

      {interviewDue ? (
        <p
          className={classes.dueRow}
          data-overdue={interviewDue.overdue || undefined}
          title={interviewDue.action ?? undefined}
          data-testid="card-due"
        >
          <Icon icon={IconCalendarEvent} size={20} className={classes.metaIcon} />
          <span className={classes.dueText}>
            <VisuallyHidden>
              {interviewDue.action ?? "Next step"}
              {interviewDue.overdue ? ", was due " : ", "}
            </VisuallyHidden>
            <time dateTime={interviewDue.dateTime}>{interviewDue.when}</time>
          </span>
          {fromGmail ? <GmailMark /> : null}
        </p>
      ) : stage === "offer" ? (
        <div className={classes.cardFooter}>
          <StageChip
            stage="offer"
            label="Offer received"
            icon={<Icon icon={IconCheck} size={16} />}
          />
          {fromGmail ? <GmailMark /> : null}
        </div>
      ) : since ? (
        <p className={`${classes.cardFooter} ${classes.dateLine}`} data-testid="card-date">
          <Icon icon={IconCalendar} size={20} className={classes.metaIcon} />
          <span className={classes.dueText}>{since}</span>
          {fromGmail ? <GmailMark /> : null}
        </p>
      ) : null}
    </article>
  );
}
