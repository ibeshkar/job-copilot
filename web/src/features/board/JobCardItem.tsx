// What: one card on the board: role, employer, where the application stands, fit, the next
//       step, where it came from, and the two things to do with it ("Move to…", "Details").
// Why: moving a card must work with the keyboard and on touch, so it is a menu on every card.
//      Dragging (wide screens only) is an extra, never the only way.
// Used by: BoardView.tsx.

"use client";

import { Button, Menu } from "@mantine/core";
import {
  IconArrowsMove,
  IconCalendarEvent,
  IconChevronDown,
  IconCoin,
  IconRoute,
} from "@tabler/icons-react";
import Link from "next/link";
import type { DragEvent } from "react";

import { StatusBadge } from "@/components";
import { workflowStateForStage, type BoardStage } from "@/theme";

import type { JobCard } from "./api";
import {
  employerLabel,
  fitLabel,
  fitTone,
  moveTargets,
  nextAction,
  originHints,
  stageLabel,
  stageOf,
} from "./board-model";
import classes from "./board.module.css";

export const DRAG_TYPE = "application/x-jobcopilot-card";

export interface JobCardItemProps {
  card: JobCard;
  onMove: (card: JobCard, to: BoardStage) => void;
  onDetails: (card: JobCard) => void;
  /** True while this card's move request is in flight. */
  moving?: boolean;
  /** Allow dragging the card to another column (wide screens). */
  draggable?: boolean;
  /** Show the stage badge (the single-stage list on narrow screens does not need it). */
  showStage?: boolean;
  headingLevel?: 3 | 4;
}

function salaryText(card: JobCard): string | null {
  const salary = card.salary;
  if (
    !salary ||
    salary.status !== "ok" ||
    salary.typical === null ||
    salary.typical === undefined
  ) {
    return null;
  }
  const amount = new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency: salary.currency || "EUR",
    maximumFractionDigits: 0,
  }).format(salary.typical);
  return `Estimated salary about ${amount}`;
}

export function JobCardItem({
  card,
  onMove,
  onDetails,
  moving = false,
  draggable = false,
  showStage = false,
  headingLevel = 3,
}: JobCardItemProps) {
  const Heading = `h${headingLevel}` as "h3" | "h4";
  const titleId = `job-card-${card.id}-title`;
  const fit = fitLabel(card);
  const next = nextAction(card);
  const workflow = workflowStateForStage(card.stage);
  const hints = originHints(card);
  const salary = salaryText(card);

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
      draggable={draggable || undefined}
      onDragStart={draggable ? onDragStart : undefined}
    >
      <Heading className={classes.cardTitle} id={titleId}>
        <Link href={`/board/${card.id}`}>{card.title}</Link>
      </Heading>
      <p className={classes.company}>{employerLabel(card)}</p>

      {showStage || fit || (workflow && workflow !== "done") ? (
        <div className={classes.badges}>
          {showStage ? <StatusBadge kind="stage" value={stageOf(card)} size="sm" /> : null}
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

      {next ? (
        <p className={classes.meta} data-overdue={next.overdue}>
          <IconCalendarEvent size={14} aria-hidden="true" className={classes.metaIcon} />
          <span>Next: {next.text}</span>
        </p>
      ) : null}
      {salary ? (
        <p className={classes.meta}>
          <IconCoin size={14} aria-hidden="true" className={classes.metaIcon} />
          <span>{salary}</span>
        </p>
      ) : null}
      {hints.length > 0 ? (
        <p className={classes.meta}>
          <IconRoute size={14} aria-hidden="true" className={classes.metaIcon} />
          <span>{hints.join(" · ")}</span>
        </p>
      ) : null}

      <div className={classes.cardActions}>
        <Menu position="bottom-start" withinPortal shadow="md" width={200}>
          <Menu.Target>
            <Button
              variant="default"
              size="compact-xs"
              leftSection={<IconArrowsMove size={12} aria-hidden="true" />}
              rightSection={<IconChevronDown size={12} aria-hidden="true" />}
              loading={moving}
              aria-label={`Move ${card.title} to another stage`}
              data-job-move={card.id}
            >
              Move to…
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Label>Now in {stageLabel(card.status)}. Move to</Menu.Label>
            {moveTargets(card).map((stage) => (
              <Menu.Item key={stage} onClick={() => onMove(card, stage)}>
                {stageLabel(stage)}
              </Menu.Item>
            ))}
          </Menu.Dropdown>
        </Menu>
        <Button
          variant="subtle"
          size="compact-xs"
          onClick={() => onDetails(card)}
          aria-label={`Details for ${card.title}`}
          data-job-details={card.id}
        >
          Details
        </Button>
      </div>
    </article>
  );
}
