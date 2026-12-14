// What: a vertical timeline of a card's moves between board stages, newest first: a source
//       icon on the line (you, Copilot Chat, the application steps, Gmail, Find jobs), the
//       move as two stage chips, who and when, the reason, and Undo on the latest move.
// Why: the job details page shows the card's history in the redesign's language. Undo is
//      offered only where the server allows it (`can_undo`: the latest move still in effect).
//      Reasons can quote outside text: rendered as plain text.
// Used by: src/features/workspace/SidePanels.tsx (HistoryPanel).

import { Button, VisuallyHidden } from "@mantine/core";
import {
  IconArrowBackUp,
  IconBrandGmail,
  IconMessageChatbot,
  IconRoute,
  IconSearch,
  IconUser,
  type TablerIcon,
} from "@tabler/icons-react";

import { boardStageStyles, isBoardStage } from "@/theme/status";

import { Icon } from "./Icon";
import { StageChip } from "./Stage";
import classes from "./StageTimeline.module.css";
import { UntrustedText } from "./UntrustedText";

export interface TimelineMove {
  id: number;
  from_status: string;
  to_status: string;
  source: string;
  reason: string;
  created_at: string;
  evidence_at?: string | null;
  undone: boolean;
  can_undo: boolean;
}

const SOURCES: Record<string, { label: string; icon: TablerIcon }> = {
  manual: { label: "You", icon: IconUser },
  copilot: { label: "Copilot Chat", icon: IconMessageChatbot },
  workflow: { label: "Application steps", icon: IconRoute },
  gmail: { label: "Gmail", icon: IconBrandGmail },
  discovery: { label: "Find jobs", icon: IconSearch },
};

export function moveSource(source: string): { label: string; icon: TablerIcon } {
  return SOURCES[source] ?? { label: source, icon: IconUser };
}

function stageLabel(status: string): string {
  return isBoardStage(status) ? boardStageStyles[status].label : status;
}

function Stage({ status }: { status: string }) {
  return isBoardStage(status) ? <StageChip stage={status} size="sm" /> : <span>{status}</span>;
}

const WHEN = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : WHEN.format(date);
}

export interface StageTimelineProps {
  moves: readonly TimelineMove[];
  onUndo: (move: TimelineMove) => void;
  /** The move whose undo is in flight. */
  undoingId?: number | null;
}

export function StageTimeline({ moves, onUndo, undoingId = null }: StageTimelineProps) {
  return (
    <ol className={classes.timeline} aria-label="Card moves, newest first">
      {moves.map((move) => {
        const source = moveSource(move.source);
        return (
          <li
            key={move.id}
            className={classes.item}
            data-undone={move.undone || undefined}
            data-testid="timeline-move"
            data-source={move.source}
          >
            <span className={classes.marker} aria-hidden="true">
              <Icon icon={source.icon} size={16} />
            </span>
            <div className={classes.body}>
              <p className={classes.move}>
                <Stage status={move.from_status} />
                <span aria-hidden="true">→</span>
                <VisuallyHidden>to</VisuallyHidden>
                <Stage status={move.to_status} />
                {move.undone ? <span className={classes.undone}>Undone</span> : null}
              </p>
              <p className={classes.meta}>
                {source.label} · <time dateTime={move.created_at}>{when(move.created_at)}</time>
                {move.evidence_at ? ` · email from ${when(move.evidence_at)}` : ""}
              </p>
              {move.reason ? (
                <UntrustedText
                  text={move.reason}
                  className={classes.reason}
                  preserveLineBreaks={false}
                />
              ) : null}
            </div>
            {move.can_undo ? (
              <Button
                variant="default"
                size="xs"
                leftSection={<Icon icon={IconArrowBackUp} size={14} />}
                onClick={() => onUndo(move)}
                loading={undoingId === move.id}
                aria-label={`Undo the move to ${stageLabel(move.to_status)}`}
              >
                Undo
              </Button>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
