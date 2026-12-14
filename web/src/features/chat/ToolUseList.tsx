// What: the tools one answer of the copilot used, as one quiet line ("Used: application
//       tracker, salary estimate") that opens to the details: each tool's name and outcome,
//       the words it was asked for, and what came back.
// Why: the user must be able to see what the copilot did to reach its answer, without the
//      details taking more room than the answer. Arguments are written by the model and
//      results may quote web pages or postings, so both are plain text through
//      <UntrustedText>: nothing is parsed as HTML or Markdown, and addresses inside them are
//      not links. Internal arguments (ids, "refresh: false") are left out. A tool that was
//      refused, failed or was declined says so on the line, and the details start open so
//      the reason is in view. Icons are Tabler icons, never the server's emoji.
// Used by: MessageList.

import { VisuallyHidden } from "@mantine/core";
import {
  IconBan,
  IconCheck,
  IconClock,
  IconHandStop,
  IconLoader2,
  IconTool,
  type TablerIcon,
} from "@tabler/icons-react";

import { Icon, UntrustedText } from "@/components";

import type { ToolUse } from "./api";
import classes from "./chat.module.css";
import {
  describeToolResult,
  readableArgEntries,
  type ToolOutcome,
  type ToolResultContext,
  type ToolResultView,
} from "./format";
import { plainToolLabel, toolIcon, toolNouns } from "./toolNames";

const STATUS_ICONS: Record<ToolOutcome, TablerIcon> = {
  done: IconCheck,
  not_done: IconBan,
  declined: IconHandStop,
  waiting: IconClock,
  running: IconLoader2,
  no_result: IconClock,
};

function ToolUseItem({ tool, view }: { tool: ToolUse; view: ToolResultView }) {
  const args = readableArgEntries(tool.args)
    .map((entry) => `${entry.name}: ${entry.value}`)
    .join(" · ");
  return (
    <li
      className={classes.tool}
      data-testid="tool-use"
      data-tool={tool.name}
      data-outcome={view.outcome}
    >
      <div className={classes.toolHeader}>
        <span className={classes.toolLabel}>
          <Icon icon={toolIcon(tool.name)} size={16} />
          {plainToolLabel(tool.label)}
        </span>
        <span className={classes.toolStatus} data-outcome={view.outcome}>
          <Icon icon={STATUS_ICONS[view.outcome]} size={14} />
          {view.status}
        </span>
      </div>
      {args ? (
        <UntrustedText
          text={args}
          as="p"
          preserveLineBreaks={false}
          lineClamp={2}
          className={classes.toolArgs}
        />
      ) : null}
      {view.outcome === "not_done" || view.outcome === "declined" ? (
        <div className={classes.toolRefusal} data-testid="tool-refusal">
          <span className={classes.toolRefusalLabel}>
            {view.outcome === "declined" ? "Nothing was done." : "Why not:"}
          </span>{" "}
          <UntrustedText text={view.text} as="span" />
        </div>
      ) : null}
      {view.outcome === "done" ? (
        <>
          <p className={classes.resultLabel}>Result (text from the tool, shown as is)</p>
          <UntrustedText text={view.text} as="div" className={classes.toolResult} />
        </>
      ) : null}
    </li>
  );
}

/** What the line adds after the names when not everything simply worked. */
function lineNote(views: ToolResultView[]): string {
  const count = (outcome: ToolOutcome): number =>
    views.filter((view) => view.outcome === outcome).length;
  const notes: string[] = [];
  if (count("not_done") > 0) notes.push(`${count("not_done")} not carried out`);
  if (count("declined") > 0) notes.push("declined by you");
  if (count("waiting") > 0) notes.push("waiting for your decision");
  return notes.join(" · ");
}

export interface ToolUseListProps {
  tools: ToolUse[];
  /** Applies to tools without a result: is the answer waiting for approval, or still running? */
  context?: ToolResultContext;
}

export function ToolUseList({ tools, context = {} }: ToolUseListProps) {
  if (tools.length === 0) return null;
  const views = tools.map((tool) => describeToolResult(tool.result, context));
  const running = views.some((view) => view.outcome === "running");
  const problem = views.some((view) => view.outcome === "not_done" || view.outcome === "declined");
  const note = lineNote(views);
  return (
    <details className={classes.toolUses} data-testid="tool-uses" open={problem || undefined}>
      <summary className={classes.toolUsesLine}>
        <Icon icon={IconTool} size={16} />
        <span>
          {running ? "Using" : "Used"}: {toolNouns(tools).join(", ")}
          {note ? <span className={classes.toolUsesNote}> · {note}</span> : null}
        </span>
        <VisuallyHidden> (show what the tools did)</VisuallyHidden>
      </summary>
      <ul className={classes.toolList} aria-label="Tools used for this answer">
        {tools.map((tool, index) => (
          <ToolUseItem
            key={`${tool.name}-${index}`}
            tool={tool}
            view={views[index] as ToolResultView}
          />
        ))}
      </ul>
    </details>
  );
}
