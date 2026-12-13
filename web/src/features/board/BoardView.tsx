// What: the board: every application in its stage (Saved, Applied, Interview, Offer,
//       Rejected), with search, "Add job", moving a card, Undo, and a card's details.
// Why: wide screens show the five columns side by side; narrow screens show one stage at a
//      time with a stage picker, so nothing scrolls sideways. A card moves through a menu that
//      works with the keyboard and on touch. After a move the page says what happened and
//      offers Undo; focus goes to that button, and back to the card afterwards.
// Used by: src/app/(app)/board/page.tsx.

"use client";

import { Button, Checkbox, Chip, Skeleton, TextInput, Title, VisuallyHidden } from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { IconPlus, IconSearch } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type DragEvent } from "react";

import { EmptyState, ErrorAlert, LinkButton, PageHeader } from "@/components";
import type { ApiError } from "@/lib/api";
import { isBoardStage, type BoardStage } from "@/theme";

import { fetchOnboarding, onboardingKeys, type OnboardingStatus } from "../onboarding/api";
import { SetupCallout } from "../onboarding/SetupCallout";

import { AddJobModal } from "./AddJobModal";
import {
  boardKeys,
  fetchBoard,
  moveJob,
  undoMove,
  type Board,
  type BoardEvent,
  type JobCard,
  type Transition,
} from "./api";
import {
  applyTransition,
  countShown,
  groupBoard,
  hasFilters,
  NO_FILTERS,
  noticeFor,
  noticeText,
  stageLabel,
  type BoardFilters,
  type MoveNotice,
  type StageColumn,
} from "./board-model";
import classes from "./board.module.css";
import { DRAG_TYPE, JobCardItem } from "./JobCardItem";
import { JobDrawer } from "./JobDrawer";

/** Below this width the five columns no longer fit: one stage at a time is shown. */
export const BOARD_COLUMNS_QUERY = "(min-width: 75em)";

const EMPTY_LANE: Record<BoardStage, string> = {
  saved: "Nothing saved. Add a job, or save one from the job search.",
  applied: "No applications sent yet.",
  interview: "Interviews show up here.",
  offer: "Offers show up here.",
  rejected: "Nothing here.",
};

interface MoveRequest {
  card: JobCard;
  to: BoardStage;
}

interface UndoRequest {
  jobId: number;
  title: string;
  eventId: number;
}

function focusCard(jobId: number): void {
  // After the list re-rendered: the card's own "Move to…" button, wherever the card now is.
  window.requestAnimationFrame(() => {
    document.querySelector<HTMLElement>(`[data-job-move="${jobId}"]`)?.focus();
  });
}

export function BoardView() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const wide = useMediaQuery(BOARD_COLUMNS_QUERY, true, { getInitialValueInEffect: false });
  // "?stage=interview" (the sidebar's Interview prep link until P6) shows that stage only.
  const stageParam = useSearchParams().get("stage");
  const onlyStage: BoardStage | null = stageParam && isBoardStage(stageParam) ? stageParam : null;
  const [filters, setFilters] = useState<BoardFilters>(NO_FILTERS);
  const [pickedStage, setStage] = useState<BoardStage>("saved");
  const stage = onlyStage ?? pickedStage;
  const [adding, setAdding] = useState(false);
  const [detailsId, setDetailsId] = useState<number | null>(null);
  const [notice, setNotice] = useState<MoveNotice | null>(null);
  const [moveError, setMoveError] = useState<{ title: string; error: ApiError } | null>(null);
  const [dropStage, setDropStage] = useState<BoardStage | null>(null);
  const undoButton = useRef<HTMLButtonElement>(null);
  const noticeRegion = useRef<HTMLDivElement>(null);

  const board = useQuery<Board, ApiError>({
    queryKey: boardKeys.board,
    queryFn: ({ signal }) => fetchBoard(signal),
  });
  const setup = useQuery<OnboardingStatus, ApiError>({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });

  const afterTransition = (transition: Transition): void => {
    queryClient.setQueryData<Board>(boardKeys.board, (current) =>
      current ? applyTransition(current, transition) : current,
    );
    void queryClient.invalidateQueries({ queryKey: boardKeys.board });
    void queryClient.invalidateQueries({ queryKey: boardKeys.job(transition.job_id) });
  };

  const move = useMutation<Transition, ApiError, MoveRequest>({
    mutationFn: ({ card, to }) => moveJob(card.id, to),
    onMutate: () => setMoveError(null),
    onSuccess: (transition, { card }) => {
      setNotice(noticeFor(card.title, transition));
      afterTransition(transition);
    },
    onError: (error, { card }) => {
      setMoveError({ title: card.title, error });
      // The card may have changed or gone in the meantime: show what the server has now.
      void queryClient.invalidateQueries({ queryKey: boardKeys.board });
    },
  });

  const undo = useMutation<Transition, ApiError, UndoRequest>({
    mutationFn: ({ jobId, eventId }) => undoMove(jobId, eventId),
    onMutate: () => setMoveError(null),
    onSuccess: (transition, { title }) => {
      setNotice(noticeFor(title, transition, true));
      afterTransition(transition);
    },
    onError: (_error, { jobId }) => {
      void queryClient.invalidateQueries({ queryKey: boardKeys.board });
      void queryClient.invalidateQueries({ queryKey: boardKeys.history(jobId) });
    },
  });

  // Keyboard and screen-reader users land on what just happened: on Undo after a move, on the
  // message itself after an undo or a move that was not applied.
  // Not while the details drawer is open: focus stays inside it.
  const drawerOpen = useRef(false);
  useEffect(() => {
    drawerOpen.current = detailsId !== null;
  }, [detailsId]);
  useEffect(() => {
    if (notice === null || drawerOpen.current) return;
    if (notice.kind === "moved" && notice.eventId !== null) undoButton.current?.focus();
    else noticeRegion.current?.focus();
  }, [notice]);

  const allColumns = groupBoard(board.data, filters);
  const columns = onlyStage
    ? allColumns.filter((column) => column.stage === onlyStage)
    : allColumns;
  const total = board.data?.total ?? 0;
  const shown = countShown(columns);
  const filtered = hasFilters(filters);
  const allCards = (board.data?.columns ?? []).flatMap((column) => column.cards);
  const detailsCard = allCards.find((card) => card.id === detailsId) ?? null;
  const movingId = move.isPending ? (move.variables?.card.id ?? null) : null;

  const requestMove = (card: JobCard, to: BoardStage): void => {
    if (move.isPending) return;
    undo.reset();
    move.mutate({ card, to });
  };

  const dismissNotice = (): void => {
    const jobId = notice?.jobId;
    setNotice(null);
    undo.reset();
    if (jobId !== undefined) focusCard(jobId);
  };

  const onDrop = (event: DragEvent<HTMLElement>, to: BoardStage): void => {
    event.preventDefault();
    setDropStage(null);
    const jobId = Number(event.dataTransfer.getData(DRAG_TYPE));
    const card = allCards.find((item) => item.id === jobId);
    if (card && card.status !== to) requestMove(card, to);
  };

  const renderCards = (column: StageColumn, single: boolean) => (
    <ul className={classes.cards} aria-label={`${column.label} jobs`}>
      {column.cards.map((card) => (
        <li key={card.id}>
          <JobCardItem
            card={card}
            onMove={requestMove}
            onDetails={(item) => {
              undo.reset();
              setDetailsId(item.id);
            }}
            moving={movingId === card.id}
            draggable={!single}
            headingLevel={3}
          />
        </li>
      ))}
    </ul>
  );

  const emptyLane = (column: StageColumn) => (
    <p className={classes.emptyLane}>
      {filtered && column.total > 0
        ? `None of the ${column.total} ${column.total === 1 ? "job" : "jobs"} here matches.`
        : EMPTY_LANE[column.stage]}
    </p>
  );

  const selected: StageColumn = columns.find((column) => column.stage === stage) ?? {
    stage,
    label: stageLabel(stage),
    cards: [],
    total: 0,
  };

  return (
    <>
      <PageHeader
        title="Applications"
        description="Every application and where it stands: Saved, Applied, Interview, Offer, Rejected."
        action={
          <Button
            leftSection={<IconPlus size={16} aria-hidden="true" />}
            onClick={() => setAdding(true)}
            // While setup is missing, the one primary action of the page is "Get started".
            variant={setup.data && !setup.data.is_ready ? "default" : "filled"}
          >
            Add job
          </Button>
        }
      />

      {setup.data ? <SetupCallout status={setup.data} boardEmpty={total === 0} /> : null}

      <ErrorAlert
        error={board.error}
        title="Couldn't load your board"
        onRetry={() => void board.refetch()}
        retrying={board.isFetching}
      />

      {board.isPending ? (
        <div className={classes.columns} role="status" aria-label="Loading your board">
          {[0, 1, 2, 3, 4].map((index) => (
            <Skeleton key={index} height={160} />
          ))}
        </div>
      ) : null}

      {board.data && total === 0 ? (
        <EmptyState
          title="No jobs on your board yet"
          description="Add a posting you found (paste its text or give its link), or search the job sources and save a role. Each job gets a fit analysis, drafts and a place in this pipeline."
          secondaryAction={
            <LinkButton href="/jobs" variant="default">
              Search job sources
            </LinkButton>
          }
        />
      ) : null}

      {board.data && total > 0 ? (
        <>
          <div className={classes.toolbar}>
            <TextInput
              className={classes.search}
              label="Search jobs"
              placeholder="Role, employer, notes"
              type="search"
              leftSection={<IconSearch size={16} aria-hidden="true" />}
              value={filters.query}
              onChange={(event) => {
                const query = event.currentTarget.value;
                setFilters((current) => ({ ...current, query }));
              }}
            />
            <Checkbox
              label="Only jobs waiting for my review"
              checked={filters.waitingOnly}
              onChange={(event) => {
                const waitingOnly = event.currentTarget.checked;
                setFilters((current) => ({ ...current, waitingOnly }));
              }}
            />
            <p className={classes.count} role="status" data-testid="board-count">
              {filtered
                ? `${shown} of ${total} ${total === 1 ? "job" : "jobs"}`
                : `${total} ${total === 1 ? "job" : "jobs"}`}
            </p>
          </div>

          {onlyStage ? (
            <div className={classes.stageOnly} data-testid="stage-only">
              <p>Showing the {stageLabel(onlyStage)} stage only.</p>
              <LinkButton href="/board" variant="default" size="sm">
                Show all stages
              </LinkButton>
            </div>
          ) : null}

          {notice ? (
            <div
              className={classes.notice}
              role="status"
              ref={noticeRegion}
              tabIndex={-1}
              data-testid="move-notice"
              data-kind={notice.kind}
            >
              <p className={classes.noticeText}>{noticeText(notice)}</p>
              <div className={classes.noticeActions}>
                {notice.kind === "moved" && notice.eventId !== null ? (
                  <Button
                    ref={undoButton}
                    variant="default"
                    size="compact-sm"
                    loading={undo.isPending}
                    onClick={() =>
                      undo.mutate({
                        jobId: notice.jobId,
                        title: notice.title,
                        eventId: notice.eventId as number,
                      })
                    }
                    aria-label={`Undo moving ${notice.title} to ${stageLabel(notice.to)}`}
                  >
                    Undo
                  </Button>
                ) : null}
                <Button variant="subtle" size="compact-sm" onClick={dismissNotice}>
                  Dismiss
                </Button>
              </div>
            </div>
          ) : null}

          {moveError ? (
            <ErrorAlert error={moveError.error} title={`“${moveError.title}” was not moved`} />
          ) : null}
          {detailsId === null ? (
            <ErrorAlert error={undo.error} title="The move was not undone" />
          ) : null}

          {filtered && shown === 0 ? (
            <EmptyState
              title="No job matches"
              description="Nothing on your board matches the search and filter. Your jobs are still there."
              action={
                <Button variant="default" onClick={() => setFilters(NO_FILTERS)}>
                  Clear search and filter
                </Button>
              }
            />
          ) : wide ? (
            <div className={classes.columns} data-testid="board-columns">
              {columns.map((column) => (
                <section
                  key={column.stage}
                  className={classes.column}
                  aria-labelledby={`column-${column.stage}`}
                  data-testid={`column-${column.stage}`}
                  data-drop={dropStage === column.stage}
                  onDragOver={(event) => {
                    if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
                    event.preventDefault();
                    event.dataTransfer.dropEffect = "move";
                    if (dropStage !== column.stage) setDropStage(column.stage);
                  }}
                  onDragLeave={() => setDropStage(null)}
                  onDrop={(event) => onDrop(event, column.stage)}
                >
                  <div className={classes.columnHeader}>
                    <Title order={2} className={classes.columnTitle} id={`column-${column.stage}`}>
                      {column.label}
                    </Title>
                    <span className={classes.columnCount}>
                      {column.cards.length}
                      <VisuallyHidden>
                        {column.cards.length === 1 ? " job" : " jobs"}
                      </VisuallyHidden>
                    </span>
                  </div>
                  {column.cards.length > 0 ? renderCards(column, false) : emptyLane(column)}
                </section>
              ))}
            </div>
          ) : (
            <div data-testid="board-list">
              <Chip.Group
                multiple={false}
                value={selected.stage}
                onChange={(value) => {
                  if (typeof value === "string" && isBoardStage(value)) setStage(value);
                }}
              >
                <div className={classes.stagePicker} role="radiogroup" aria-label="Stage">
                  {columns.map((column) => (
                    <Chip key={column.stage} value={column.stage} variant="outline">
                      {column.label} ({column.cards.length})
                    </Chip>
                  ))}
                </div>
              </Chip.Group>
              <section aria-labelledby="stage-list-title" data-testid={`column-${selected.stage}`}>
                <Title order={2} size="h4" id="stage-list-title" className={classes.listTitle}>
                  {selected.label}
                </Title>
                {selected.cards.length > 0 ? renderCards(selected, true) : emptyLane(selected)}
              </section>
            </div>
          )}
        </>
      ) : null}

      <AddJobModal
        opened={adding}
        onClose={() => setAdding(false)}
        onCreated={(job) => {
          setAdding(false);
          router.push(`/board/${job.id}`);
        }}
      />

      <JobDrawer
        card={detailsCard}
        onClose={() => {
          undo.reset();
          setDetailsId(null);
        }}
        onUndo={(card: JobCard, event: BoardEvent) =>
          undo.mutate({ jobId: card.id, title: card.title, eventId: event.id })
        }
        undoingEventId={undo.isPending ? (undo.variables?.eventId ?? null) : null}
        undoError={detailsId !== null ? undo.error : null}
        onApplied={(card, transition) => {
          setNotice(noticeFor(card.title, transition));
          afterTransition(transition);
        }}
        onDeleted={() => {
          setNotice(null);
          setDetailsId(null);
        }}
      />
    </>
  );
}
