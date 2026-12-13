// What: the board's columns on wide screens: Saved, Applied, Interview and Offer side by side,
//       each with a dot, its name, a count and "+ Add" at the bottom, then the Closed column
//       (Rejected), collapsed to a narrow strip until the user opens it.
// Why: the mockup shows four columns; rejected applications stay one click away instead of
//      disappearing, so their history and undo remain reachable (plan, deviation 4). A card
//      can be dropped on any column, the collapsed strip included. Only this row scrolls
//      sideways when the window is too narrow for 272 px columns.
// Used by: BoardView.tsx.

"use client";

import { Button, Title, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { IconChevronLeft, IconChevronRight, IconPlus } from "@tabler/icons-react";
import { useState, type DragEvent, type ReactNode } from "react";

import { Icon, StageDot } from "@/components";
import type { BoardStage } from "@/theme";

import type { StageColumn } from "./board-model";
import classes from "./board.module.css";
import { DRAG_TYPE } from "./JobCardItem";

/** The Closed column's title: it holds the Rejected stage. */
export const CLOSED_LABEL = "Closed";

export interface BoardColumnsProps {
  columns: readonly StageColumn[];
  /** One card per item, already wrapped in its <li>. */
  renderCards: (column: StageColumn) => ReactNode;
  /** What an empty column says (depends on the filters). */
  renderEmpty: (column: StageColumn) => ReactNode;
  /** A card with this id was dropped on `stage`. */
  onDropCard: (jobId: number, stage: BoardStage) => void;
  /** "+ Add" of a column: add an application that starts in this stage. */
  onAdd: (stage: BoardStage) => void;
  closedOpen: boolean;
  onClosedOpenChange: (open: boolean) => void;
  /** True when only one stage is shown (?stage=…). */
  single?: boolean;
}

export function BoardColumns({
  columns,
  renderCards,
  renderEmpty,
  onDropCard,
  onAdd,
  closedOpen,
  onClosedOpenChange,
  single = false,
}: BoardColumnsProps) {
  const [dropStage, setDropStage] = useState<BoardStage | null>(null);

  const dropProps = (stage: BoardStage) => ({
    "data-drop": dropStage === stage || undefined,
    onDragOver: (event: DragEvent<HTMLElement>) => {
      if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      if (dropStage !== stage) setDropStage(stage);
    },
    onDragLeave: (event: DragEvent<HTMLElement>) => {
      // Moving between the column's own children is not leaving it.
      if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
      setDropStage(null);
    },
    onDrop: (event: DragEvent<HTMLElement>) => {
      event.preventDefault();
      setDropStage(null);
      const jobId = Number(event.dataTransfer.getData(DRAG_TYPE));
      if (jobId) onDropCard(jobId, stage);
    },
  });

  return (
    <div className={classes.columns} data-testid="board-columns" data-single={single || undefined}>
      {columns.map((column) => {
        const closed = column.stage === "rejected";
        const title = closed ? CLOSED_LABEL : column.label;
        const count = column.cards.length;
        const countText = `${count} ${count === 1 ? "job" : "jobs"}`;

        if (closed && !closedOpen && !single) {
          return (
            <section
              key={column.stage}
              className={classes.column}
              data-collapsed
              aria-labelledby="column-rejected"
              data-testid="column-rejected"
              {...dropProps(column.stage)}
            >
              <UnstyledButton
                className={classes.closedStrip}
                onClick={() => onClosedOpenChange(true)}
                aria-expanded={false}
                aria-controls="column-rejected-cards"
              >
                <Icon icon={IconChevronLeft} size={16} />
                <span className={classes.closedStripLabel} id="column-rejected">
                  {CLOSED_LABEL}
                  <VisuallyHidden>{`, ${countText} (rejected). Show the column`}</VisuallyHidden>
                </span>
                <span className={classes.closedStripCount} data-numeric aria-hidden="true">
                  {count}
                </span>
              </UnstyledButton>
            </section>
          );
        }

        return (
          <section
            key={column.stage}
            className={classes.column}
            aria-labelledby={`column-${column.stage}`}
            data-testid={`column-${column.stage}`}
            data-stage={column.stage}
            {...dropProps(column.stage)}
          >
            <div className={classes.columnHeader}>
              <Title order={2} className={classes.columnTitle} id={`column-${column.stage}`}>
                <StageDot stage={column.stage} label={title} />
              </Title>
              <span className={classes.columnCount} data-numeric>
                {count}
                <VisuallyHidden>{count === 1 ? " job" : " jobs"}</VisuallyHidden>
              </span>
              {closed && !single ? (
                <UnstyledButton
                  className={classes.collapse}
                  onClick={() => onClosedOpenChange(false)}
                  aria-expanded
                  aria-controls="column-rejected-cards"
                  aria-label="Hide the Closed column"
                >
                  <Icon icon={IconChevronRight} size={20} />
                </UnstyledButton>
              ) : null}
            </div>
            <div className={classes.columnBody} id={`column-${column.stage}-cards`}>
              {count > 0 ? renderCards(column) : renderEmpty(column)}
            </div>
            <Button
              variant="subtle"
              color="gray"
              className={classes.addInColumn}
              leftSection={<Icon icon={IconPlus} size={20} />}
              onClick={() => onAdd(column.stage)}
              aria-label={`Add an application to ${title}`}
            >
              Add
            </Button>
          </section>
        );
      })}
    </div>
  );
}
