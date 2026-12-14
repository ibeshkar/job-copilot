// What: the List view of Applications: one table row per application (company, role, stage,
//       location, last change, next action), sortable by every column header.
// Why: a long pipeline is easier to scan and sort as a table than as columns. The headers are
//      buttons with aria-sort, the role is a real link (the keyboard path to the job), a click
//      anywhere else on a row opens the job too, and the "…" menu moves the card like on the
//      board (with the same Undo).
// Used by: BoardView.tsx.

"use client";

import { Table, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { IconArrowDown, IconArrowUp, IconSelector } from "@tabler/icons-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { MouseEvent } from "react";

import { CompanyLogo, Icon, StageChip } from "@/components";
import type { BoardStage } from "@/theme";

import type { JobCard } from "./api";
import {
  dueLine,
  employerLabel,
  firstDirection,
  formatShortDate,
  stageDate,
  stageOf,
  whereLabel,
  type BoardSort,
  type SortKey,
} from "./board-model";
import classes from "./board.module.css";
import { CardMenu } from "./CardMenu";
import { GmailMark } from "./JobCardItem";

const COLUMNS: readonly { key: SortKey; label: string }[] = [
  { key: "company", label: "Company" },
  { key: "role", label: "Role" },
  { key: "stage", label: "Stage" },
  { key: "location", label: "Location" },
  { key: "stage_date", label: "Last change" },
  { key: "next", label: "Next action" },
];

const DIRECTION_WORDS = { asc: "ascending", desc: "descending" } as const;

export interface BoardTableProps {
  cards: readonly JobCard[];
  sort: BoardSort;
  onSortChange: (sort: BoardSort) => void;
  onMove: (card: JobCard, to: BoardStage) => void;
  onDetails: (card: JobCard) => void;
  movingId: number | null;
  selectedId: number | null;
}

function fromControl(event: MouseEvent<HTMLElement>): boolean {
  const target = event.target as HTMLElement;
  return Boolean(target.closest("a, button, [role='menuitem'], [role='menu']"));
}

export function BoardTable({
  cards,
  sort,
  onSortChange,
  onMove,
  onDetails,
  movingId,
  selectedId,
}: BoardTableProps) {
  const router = useRouter();
  const sortedBy = COLUMNS.find((column) => column.key === sort.key);

  const choose = (key: SortKey): void => {
    if (sort.key === key) {
      onSortChange({ key, direction: sort.direction === "asc" ? "desc" : "asc" });
    } else {
      onSortChange({ key, direction: firstDirection(key) });
    }
  };

  return (
    <div className={classes.tableWrap}>
      <Table className={classes.table} highlightOnHover stickyHeader data-testid="board-table">
        <caption>
          <VisuallyHidden>
            Applications
            {sortedBy ? `, sorted by ${sortedBy.label}, ${DIRECTION_WORDS[sort.direction]}` : ""}
          </VisuallyHidden>
        </caption>
        <Table.Thead>
          <Table.Tr>
            {COLUMNS.map((column) => {
              const active = sort.key === column.key;
              const arrow = !active
                ? IconSelector
                : sort.direction === "asc"
                  ? IconArrowUp
                  : IconArrowDown;
              return (
                <Table.Th
                  key={column.key}
                  aria-sort={active ? DIRECTION_WORDS[sort.direction] : undefined}
                  className={classes.th}
                >
                  <UnstyledButton
                    className={classes.sortButton}
                    data-active={active || undefined}
                    onClick={() => choose(column.key)}
                  >
                    {column.label}
                    <Icon icon={arrow} size={16} className={classes.sortIcon} />
                  </UnstyledButton>
                </Table.Th>
              );
            })}
            <Table.Th className={classes.th}>
              <VisuallyHidden>Actions</VisuallyHidden>
            </Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {cards.map((card) => {
            const stage = stageOf(card);
            const changed = stageDate(card);
            const due = dueLine(card);
            const where = whereLabel(card);
            return (
              <Table.Tr
                key={card.id}
                className={classes.row}
                data-selected={selectedId === card.id || undefined}
                data-testid="board-row"
                data-job-id={card.id}
                onClick={(event) => {
                  if (!fromControl(event)) router.push(`/board/${card.id}`);
                }}
              >
                <Table.Td className={classes.textCell}>
                  <span className={classes.companyCell}>
                    <CompanyLogo
                      name={card.company_known ? card.company : null}
                      domain={card.company_domain}
                      size={24}
                    />
                    <span data-unknown={!card.company_known || undefined}>
                      {employerLabel(card)}
                    </span>
                  </span>
                </Table.Td>
                <Table.Td className={`${classes.roleCell} ${classes.textCell}`}>
                  <Link href={`/board/${card.id}`}>{card.title}</Link>
                </Table.Td>
                <Table.Td>
                  <span className={classes.stageCell}>
                    <StageChip stage={stage} size="sm" />
                    {card.status_source === "gmail" ? <GmailMark /> : null}
                  </span>
                </Table.Td>
                <Table.Td className={`${classes.mutedCell} ${classes.textCell}`}>
                  {where ?? "—"}
                </Table.Td>
                <Table.Td className={classes.mutedCell} data-numeric>
                  {changed ? (
                    <time dateTime={changed.toISOString()}>{formatShortDate(changed)}</time>
                  ) : (
                    "—"
                  )}
                </Table.Td>
                <Table.Td className={classes.mutedCell}>
                  {due ? (
                    <span data-overdue={due.overdue || undefined} className={classes.nextCell}>
                      <time dateTime={due.dateTime} data-numeric>
                        {due.when}
                      </time>
                      {due.action ? <span>{due.action}</span> : null}
                    </span>
                  ) : (
                    "—"
                  )}
                </Table.Td>
                <Table.Td className={classes.actionsCell}>
                  <CardMenu
                    card={card}
                    onMove={onMove}
                    onDetails={onDetails}
                    moving={movingId === card.id}
                  />
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </div>
  );
}
