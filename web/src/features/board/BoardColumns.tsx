// What: the board's columns on wide screens: Saved, Applied, Interview and Offer side by side,
//       each with a dot, its name, a count and "+ Add" at the bottom, then the Closed column
//       (Rejected), collapsed to a narrow strip until the user opens it.
// Why: the mockup shows four columns; rejected applications stay one click away instead of
//      disappearing, so their history and undo remain reachable (plan, deviation 4). A card
//      can be dropped on any column, the collapsed strip included. Only this row scrolls
//      sideways when the window is too narrow for 272 px columns; then a fade on the edge and
//      "Scroll columns left/right" buttons show that more columns are there (smooth scrolling
//      only without reduced motion). The columns fill the height the page leaves them.
// Used by: BoardView.tsx.

"use client";

import { Button, Title, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { useReducedMotion } from "@mantine/hooks";
import { IconChevronLeft, IconChevronRight, IconPlus } from "@tabler/icons-react";
import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";

import { Icon, StageDot } from "@/components";
import type { BoardStage } from "@/theme";

import type { StageColumn } from "./board-model";
import classes from "./board.module.css";
import { DRAG_TYPE } from "./JobCardItem";

/** The Closed column's title: it holds the Rejected stage. */
export const CLOSED_LABEL = "Closed";

/** The id of the scrolling row, for the scroll buttons' aria-controls. */
const COLUMNS_ID = "board-columns";

/** One column and its gap: the least one scroll button press moves. */
const COLUMN_STEP = 288;

export interface ScrollEdges {
  /** Columns are hidden on the left (the row is scrolled). */
  before: boolean;
  /** Columns are hidden on the right. */
  after: boolean;
}

/** Which sides of a sideways-scrolling box hide content (1 px slack for sub-pixel widths). */
export function scrollEdges(box: {
  scrollLeft: number;
  clientWidth: number;
  scrollWidth: number;
}): ScrollEdges {
  return {
    before: box.scrollLeft > 1,
    after: box.scrollLeft + box.clientWidth < box.scrollWidth - 1,
  };
}

/** How far one press scrolls: the visible width less one column, at least one column. */
export function scrollStep(clientWidth: number): number {
  return Math.max(COLUMN_STEP, clientWidth - COLUMN_STEP);
}

/** Tracks which edges of the row hide columns, on scroll and whenever a size changes. */
function useScrollEdges(layoutKey: string) {
  const ref = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState<ScrollEdges>({ before: false, after: false });

  const measure = useCallback(() => {
    const box = ref.current;
    if (!box) return;
    const next = scrollEdges(box);
    setEdges((current) =>
      current.before === next.before && current.after === next.after ? current : next,
    );
  }, []);

  useEffect(() => {
    const box = ref.current;
    if (!box) return;
    measure();
    box.addEventListener("scroll", measure, { passive: true });
    // The row's own width (window resize) and its columns' widths (Closed opened) both count.
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    for (const child of Array.from(box.children)) observer.observe(child);
    return () => {
      box.removeEventListener("scroll", measure);
      observer.disconnect();
    };
  }, [measure, layoutKey]);

  return { ref, edges };
}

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
  const reduceMotion = useReducedMotion();
  const layoutKey = `${columns.map((column) => column.stage).join()}|${closedOpen}|${single}`;
  const { ref: rowRef, edges } = useScrollEdges(layoutKey);
  const beforeButton = useRef<HTMLButtonElement>(null);
  const afterButton = useRef<HTMLButtonElement>(null);
  const [focusedSide, setFocusedSide] = useState<"before" | "after" | null>(null);

  // A button disappears at its end of the row; if it had the focus, the other one takes it.
  useEffect(() => {
    if (focusedSide === "after" && !edges.after) beforeButton.current?.focus();
    if (focusedSide === "before" && !edges.before) afterButton.current?.focus();
  }, [edges, focusedSide]);

  const scrollRow = (direction: 1 | -1) => {
    const row = rowRef.current;
    if (!row) return;
    row.scrollBy({
      left: direction * scrollStep(row.clientWidth),
      behavior: reduceMotion ? "auto" : "smooth",
    });
  };

  const scrollButton = (side: "before" | "after") => (
    <UnstyledButton
      ref={side === "before" ? beforeButton : afterButton}
      className={classes.scrollButton}
      data-side={side}
      onClick={() => scrollRow(side === "before" ? -1 : 1)}
      onFocus={() => setFocusedSide(side)}
      onBlur={() => setFocusedSide(null)}
      aria-controls={COLUMNS_ID}
      aria-label={side === "before" ? "Scroll columns left" : "Scroll columns right"}
      data-testid={`scroll-columns-${side === "before" ? "left" : "right"}`}
    >
      <Icon icon={side === "before" ? IconChevronLeft : IconChevronRight} size={20} />
    </UnstyledButton>
  );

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
    <div
      className={classes.columnsFrame}
      data-before={edges.before || undefined}
      data-after={edges.after || undefined}
    >
      {/* Before the row in the tab order, so keyboard users learn about hidden columns first. */}
      {edges.before ? scrollButton("before") : null}
      {edges.after ? scrollButton("after") : null}
      <div className={classes.fade} data-side="before" aria-hidden="true" />
      <div className={classes.fade} data-side="after" aria-hidden="true" />
      <div
        ref={rowRef}
        id={COLUMNS_ID}
        className={classes.columns}
        data-testid="board-columns"
        data-single={single || undefined}
      >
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
    </div>
  );
}
