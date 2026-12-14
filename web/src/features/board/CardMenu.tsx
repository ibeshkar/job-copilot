// What: the "…" button of a board card or list row: move it to another stage, open its details
//       beside the board, or open its page.
// Why: moving must work with the keyboard and on touch, so every card and row has this menu;
//      dragging is an extra on wide screens, never the only way. After a move, focus comes
//      back to this button (data-job-move), wherever the card now is.
// Used by: JobCardItem.tsx, BoardTable.tsx.

"use client";

import { ActionIcon, Menu } from "@mantine/core";
import {
  IconArrowRight,
  IconDots,
  IconExternalLink,
  IconLayoutSidebarRight,
} from "@tabler/icons-react";
import Link from "next/link";

import { Icon } from "@/components";
import type { BoardStage } from "@/theme";

import type { JobCard } from "./api";
import { moveTargets, stageLabel } from "./board-model";

export interface CardMenuProps {
  card: JobCard;
  onMove: (card: JobCard, to: BoardStage) => void;
  onDetails: (card: JobCard) => void;
  /** True while this card's move request is in flight. */
  moving?: boolean;
  /** Show "Open job page" (not for Help's practice cards, which have no page). */
  withJobPage?: boolean;
}

export function CardMenu({
  card,
  onMove,
  onDetails,
  moving = false,
  withJobPage = true,
}: CardMenuProps) {
  return (
    <Menu position="bottom-end" withinPortal shadow="md" width={220}>
      <Menu.Target>
        <ActionIcon
          variant="subtle"
          color="gray"
          size="md"
          loading={moving}
          aria-label={`Move or open ${card.title}`}
          data-job-move={card.id}
        >
          <Icon icon={IconDots} size={20} />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Label>Now in {stageLabel(card.status)}. Move to</Menu.Label>
        {moveTargets(card).map((stage) => (
          <Menu.Item
            key={stage}
            leftSection={<Icon icon={IconArrowRight} size={16} />}
            onClick={() => onMove(card, stage)}
          >
            {stageLabel(stage)}
          </Menu.Item>
        ))}
        <Menu.Divider />
        <Menu.Item
          leftSection={<Icon icon={IconLayoutSidebarRight} size={16} />}
          onClick={() => onDetails(card)}
          data-job-details={card.id}
        >
          Details and history
        </Menu.Item>
        {withJobPage ? (
          <Menu.Item
            component={Link}
            href={`/board/${card.id}`}
            leftSection={<Icon icon={IconExternalLink} size={16} />}
          >
            Open job page
          </Menu.Item>
        ) : null}
      </Menu.Dropdown>
    </Menu>
  );
}
