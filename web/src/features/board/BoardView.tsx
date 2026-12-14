// What: Applications: every application in its stage, as a Board (columns Saved, Applied,
//       Interview, Offer and a collapsible Closed column) or as a List (a sortable table), with
//       Filter and Sort, "Add application" (from the header or a column's "+ Add"), moving a
//       card, Undo, and a card's details beside the board.
// Why: the first page of the redesign (docs/design/reference/01-applications-board.png). Wide
//      screens show the columns side by side (only they scroll sideways); phones show one stage
//      at a time with a stage picker. A card moves through a menu that works with the keyboard
//      and on touch, or by dragging. After a move a toast says what happened and offers Undo;
//      focus goes to that button, and back to the card afterwards. The chosen view is kept in
//      the address (?view=list), the open Closed column in this browser, per user.
// Used by: src/app/(app)/board/page.tsx.

"use client";

import {
  Button,
  Checkbox,
  Chip,
  Skeleton,
  Tabs,
  TextInput,
  Title,
  VisuallyHidden,
} from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { IconCircleCheck, IconPlus, IconSearch } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import {
  EmptyState,
  ErrorAlert,
  FilterMenu,
  Icon,
  LinkButton,
  PageHeader,
  SortMenu,
} from "@/components";
import { useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { useStoredValue, writeStored } from "@/lib/browser-storage";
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
import { BoardColumns, CLOSED_LABEL } from "./BoardColumns";
import {
  applyTransition,
  closedColumnKey,
  countShown,
  DEFAULT_SORT,
  groupBoard,
  hasFilters,
  NO_FILTERS,
  noticeFor,
  noticeText,
  SORT_CHOICES,
  sortCards,
  stageLabel,
  viewFromParam,
  type BoardFilters,
  type BoardSort,
  type BoardViewMode,
  type MoveNotice,
  type SortKey,
  type StageColumn,
} from "./board-model";
import classes from "./board.module.css";
import { BoardTable } from "./BoardTable";
import { GmailSyncChip } from "./GmailSyncChip";
import { JobCardItem } from "./JobCardItem";
import { JobDrawer } from "./JobDrawer";

/** From this width the columns are shown side by side (they scroll sideways if needed). */
export const BOARD_COLUMNS_QUERY = "(min-width: 48em)";

const EMPTY_LANE: Record<BoardStage, string> = {
  saved: "Nothing saved. Add a job, or save one from Find jobs.",
  applied: "No applications sent yet.",
  interview: "Interviews show up here.",
  offer: "Offers show up here.",
  rejected: "Rejected applications show up here.",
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
  // After the list re-rendered: the card's own "…" button, wherever the card now is.
  window.requestAnimationFrame(() => {
    document.querySelector<HTMLElement>(`[data-job-move="${jobId}"]`)?.focus();
  });
}

function sortChoice(sort: BoardSort): SortKey | null {
  const choice = SORT_CHOICES.find(
    (item) => item.key === sort.key && item.direction === sort.direction,
  );
  return choice ? choice.key : null;
}

export function BoardView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const user = useUser();
  const queryClient = useQueryClient();
  const wide = useMediaQuery(BOARD_COLUMNS_QUERY, true, { getInitialValueInEffect: false });
  // "?stage=interview" (an Overview tile, a stage link) shows that stage only.
  const stageParam = params.get("stage");
  const onlyStage: BoardStage | null = stageParam && isBoardStage(stageParam) ? stageParam : null;
  const view = viewFromParam(params.get("view"));
  const [filters, setFilters] = useState<BoardFilters>(NO_FILTERS);
  const [sort, setSort] = useState<BoardSort>(DEFAULT_SORT);
  const [pickedStage, setStage] = useState<BoardStage>("saved");
  const stage = onlyStage ?? pickedStage;
  const [addStage, setAddStage] = useState<BoardStage | null>(null);
  const [detailsId, setDetailsId] = useState<number | null>(null);
  const [notice, setNotice] = useState<MoveNotice | null>(null);
  const [moveError, setMoveError] = useState<{ title: string; error: ApiError } | null>(null);
  const undoButton = useRef<HTMLButtonElement>(null);
  const noticeRegion = useRef<HTMLDivElement>(null);
  const closedKey = closedColumnKey(user.id);
  const closedOpen = useStoredValue("local", closedKey) === "1";

  // From the search palette: "?q=" (a company it found) starts the text filter with that name,
  // "?add=1" (its "Add job" action) opens the Add job dialog. Applied once while rendering
  // (not in an effect), then dropped from the address so a reload or Back doesn't apply them
  // again.
  const queryParam = params.get("q");
  const addParam = params.get("add") === "1";
  const paletteKey = queryParam !== null || addParam ? `${queryParam ?? ""}|${addParam}` : null;
  const [appliedPaletteKey, setAppliedPaletteKey] = useState<string | null>(null);
  if (paletteKey !== appliedPaletteKey) {
    setAppliedPaletteKey(paletteKey);
    if (queryParam !== null) {
      setFilters((current) => ({ ...current, query: queryParam.slice(0, 100) }));
    }
    if (addParam) setAddStage("saved");
  }
  useEffect(() => {
    if (paletteKey === null) return;
    const query = new URLSearchParams(params.toString());
    query.delete("q");
    query.delete("add");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  }, [paletteKey, params, pathname, router]);

  const board = useQuery<Board, ApiError>({
    queryKey: boardKeys.board,
    queryFn: ({ signal }) => fetchBoard(signal),
  });
  const setup = useQuery<OnboardingStatus, ApiError>({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });

  const setView = (next: BoardViewMode): void => {
    const query = new URLSearchParams(params.toString());
    if (next === "list") query.set("view", "list");
    else query.delete("view");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };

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

  const allColumns = groupBoard(board.data, filters, sort);
  const columns = onlyStage
    ? allColumns.filter((column) => column.stage === onlyStage)
    : allColumns;
  const total = board.data?.total ?? 0;
  const shown = countShown(columns);
  const filtered = hasFilters(filters);
  const activeFilters = (filters.query.trim() ? 1 : 0) + (filters.waitingOnly ? 1 : 0);
  const allCards = (board.data?.columns ?? []).flatMap((column) => column.cards);
  const detailsCard = allCards.find((card) => card.id === detailsId) ?? null;
  const movingId = move.isPending ? (move.variables?.card.id ?? null) : null;
  const setupMissing = Boolean(setup.data && !setup.data.is_ready);

  const requestMove = (card: JobCard, to: BoardStage): void => {
    if (move.isPending) return;
    undo.reset();
    move.mutate({ card, to });
  };

  const openDetails = (card: JobCard): void => {
    undo.reset();
    setDetailsId(card.id);
  };

  const dismissNotice = (): void => {
    const jobId = notice?.jobId;
    setNotice(null);
    undo.reset();
    if (jobId !== undefined) focusCard(jobId);
  };

  const onDropCard = (jobId: number, to: BoardStage): void => {
    const card = allCards.find((item) => item.id === jobId);
    if (card && card.status !== to) requestMove(card, to);
  };

  const setClosedOpen = (open: boolean): void => {
    writeStored("local", closedKey, open ? "1" : "0");
  };

  const renderCards = (column: StageColumn, single: boolean) => (
    <ul className={classes.cards} aria-label={`${column.label} jobs`}>
      {column.cards.map((card) => (
        <li key={card.id}>
          <JobCardItem
            card={card}
            onMove={requestMove}
            onDetails={openDetails}
            moving={movingId === card.id}
            draggable={!single}
            selected={detailsId === card.id}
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

  const noMatch = (
    <EmptyState
      title="No job matches"
      description="Nothing on your board matches the search and filter. Your jobs are still there."
      action={
        <Button variant="default" onClick={() => setFilters(NO_FILTERS)}>
          Clear search and filter
        </Button>
      }
    />
  );

  const boardPanel = wide ? (
    <BoardColumns
      columns={columns}
      renderCards={(column) => renderCards(column, false)}
      renderEmpty={emptyLane}
      onDropCard={onDropCard}
      onAdd={(to) => setAddStage(to)}
      closedOpen={closedOpen}
      onClosedOpenChange={setClosedOpen}
      single={onlyStage !== null}
    />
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
        <div className={classes.listHeader}>
          <Title order={2} size="h4" id="stage-list-title" className={classes.listTitle}>
            {selected.label}
          </Title>
          <Button
            variant="subtle"
            size="compact-md"
            leftSection={<Icon icon={IconPlus} size={20} />}
            onClick={() => setAddStage(selected.stage)}
            aria-label={`Add an application to ${selected.stage === "rejected" ? CLOSED_LABEL : selected.label}`}
          >
            Add
          </Button>
        </div>
        {selected.cards.length > 0 ? renderCards(selected, true) : emptyLane(selected)}
      </section>
    </div>
  );

  const listCards = sortCards(
    columns.flatMap((column) => column.cards),
    sort,
  );

  return (
    // The board fills the window: its columns take the height left under the header and the
    // tabs, and their cards scroll inside them (the page itself never scrolls from 960 px).
    <div className={classes.page} data-fill-viewport>
      <PageHeader
        title="Applications"
        secondaryActions={<GmailSyncChip />}
        action={
          <Button
            leftSection={<Icon icon={IconPlus} size={20} />}
            onClick={() => setAddStage("saved")}
            // While setup is missing or the board is empty, the page's one primary action is
            // elsewhere ("Get started", "Add your first job").
            variant={setupMissing || (board.data && total === 0) ? "default" : "filled"}
          >
            Add application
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
        <div className={classes.loading} role="status" aria-label="Loading your board">
          {[0, 1, 2, 3].map((index) => (
            <Skeleton key={index} height={320} radius="lg" />
          ))}
        </div>
      ) : null}

      {board.data && total === 0 ? (
        <EmptyState
          title="No applications yet"
          description="Add a job you found (paste its posting or give its link), or search the job sources and save a role. Each application gets a fit analysis, drafts and a place on this board."
          action={
            <Button
              leftSection={<Icon icon={IconPlus} size={20} />}
              variant={setupMissing ? "default" : "filled"}
              onClick={() => setAddStage("saved")}
            >
              Add your first job
            </Button>
          }
          secondaryAction={
            <LinkButton href="/jobs" variant="default">
              Find jobs
            </LinkButton>
          }
        />
      ) : null}

      {board.data && total > 0 ? (
        <Tabs
          value={view}
          onChange={(value) => setView(value === "list" ? "list" : "board")}
          keepMounted={false}
          activateTabWithKeyboard
          className={classes.tabs}
        >
          <div className={classes.tabsRow}>
            <Tabs.List aria-label="Show applications as" className={classes.tabsList}>
              <Tabs.Tab value="board" className={classes.tab}>
                Board
              </Tabs.Tab>
              <Tabs.Tab value="list" className={classes.tab}>
                List
              </Tabs.Tab>
            </Tabs.List>
            <div className={classes.tools}>
              {filtered ? (
                <p className={classes.count} role="status" data-testid="board-count">
                  {`${shown} of ${total} ${total === 1 ? "job" : "jobs"}`}
                </p>
              ) : (
                <VisuallyHidden role="status" data-testid="board-count">
                  {`${total} ${total === 1 ? "job" : "jobs"}`}
                </VisuallyHidden>
              )}
              <FilterMenu
                title="Filter applications"
                activeCount={activeFilters}
                onClear={() => setFilters(NO_FILTERS)}
              >
                <TextInput
                  label="Search applications"
                  placeholder="Role, employer, location, notes"
                  type="search"
                  size="sm"
                  leftSection={<Icon icon={IconSearch} size={16} />}
                  value={filters.query}
                  onChange={(event) => {
                    const query = event.currentTarget.value;
                    setFilters((current) => ({ ...current, query }));
                  }}
                  data-autofocus
                />
                <Checkbox
                  label="Only jobs waiting for my review"
                  checked={filters.waitingOnly}
                  onChange={(event) => {
                    const waitingOnly = event.currentTarget.checked;
                    setFilters((current) => ({ ...current, waitingOnly }));
                  }}
                />
              </FilterMenu>
              <SortMenu
                options={SORT_CHOICES.map((choice) => ({ value: choice.key, label: choice.label }))}
                value={sortChoice(sort)}
                onChange={(key) => {
                  const choice = SORT_CHOICES.find((item) => item.key === key);
                  if (choice) setSort({ key: choice.key, direction: choice.direction });
                }}
              />
            </div>
          </div>

          {onlyStage ? (
            <div className={classes.stageOnly} data-testid="stage-only">
              <p>Showing the {stageLabel(onlyStage)} stage only.</p>
              <LinkButton href="/board" variant="default" size="sm">
                Show all stages
              </LinkButton>
            </div>
          ) : null}

          {moveError ? (
            <ErrorAlert error={moveError.error} title={`“${moveError.title}” was not moved`} />
          ) : null}
          {detailsId === null ? (
            <ErrorAlert error={undo.error} title="The move was not undone" />
          ) : null}

          <Tabs.Panel value="board" className={`${classes.panel} ${classes.boardPanel}`}>
            {filtered && shown === 0 ? noMatch : boardPanel}
          </Tabs.Panel>
          <Tabs.Panel value="list" className={`${classes.panel} ${classes.listPanel}`}>
            {filtered && shown === 0 ? (
              noMatch
            ) : (
              <BoardTable
                cards={listCards}
                sort={sort}
                onSortChange={setSort}
                onMove={requestMove}
                onDetails={openDetails}
                movingId={movingId}
                selectedId={detailsId}
              />
            )}
          </Tabs.Panel>
        </Tabs>
      ) : null}

      {notice ? (
        <div
          className={classes.toast}
          role="status"
          ref={noticeRegion}
          tabIndex={-1}
          data-testid="move-notice"
          data-kind={notice.kind}
        >
          <Icon icon={IconCircleCheck} size={20} className={classes.toastIcon} />
          <p className={classes.noticeText}>{noticeText(notice)}</p>
          <div className={classes.noticeActions}>
            {notice.kind === "moved" && notice.eventId !== null ? (
              <Button
                ref={undoButton}
                variant="default"
                size="compact-md"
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
            <Button variant="subtle" size="compact-md" onClick={dismissNotice}>
              Dismiss
            </Button>
          </div>
        </div>
      ) : null}

      <AddJobModal
        opened={addStage !== null}
        stage={addStage ?? "saved"}
        onClose={() => setAddStage(null)}
        onCreated={(job) => {
          setAddStage(null);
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
    </div>
  );
}
