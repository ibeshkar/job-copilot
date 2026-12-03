// What: the tools one answer of the copilot used: each tool's name, what it was asked
//       (arguments) and what came back (result).
// Why: the user must be able to see what the copilot did to reach its answer. Arguments are
//      written by the model and results may quote web pages or postings, so both are shown as
//      plain text through <UntrustedText>: nothing is parsed as HTML or Markdown, and
//      addresses inside them are not turned into links. A tool that was refused, failed or
//      was declined says so beside its name, with the reason in view.
// Used by: MessageList.

import { VisuallyHidden } from "@mantine/core";
import { IconBan, IconCheck, IconClock, IconHandStop, IconLoader2 } from "@tabler/icons-react";
import type { ReactNode } from "react";

import { UntrustedText } from "@/components";

import type { ToolUse } from "./api";
import classes from "./chat.module.css";
import {
  argEntries,
  argSummary,
  describeToolResult,
  type ToolOutcome,
  type ToolResultContext,
} from "./format";

const ICONS: Record<ToolOutcome, ReactNode> = {
  done: <IconCheck size={14} aria-hidden="true" />,
  not_done: <IconBan size={14} aria-hidden="true" />,
  declined: <IconHandStop size={14} aria-hidden="true" />,
  waiting: <IconClock size={14} aria-hidden="true" />,
  running: <IconLoader2 size={14} aria-hidden="true" />,
  no_result: <IconClock size={14} aria-hidden="true" />,
};

function ToolUseItem({ tool, context }: { tool: ToolUse; context: ToolResultContext }) {
  const view = describeToolResult(tool.result, context);
  const entries = argEntries(tool.args);
  const summary = argSummary(tool.args);
  return (
    <li
      className={classes.tool}
      data-testid="tool-use"
      data-tool={tool.name}
      data-outcome={view.outcome}
    >
      <div className={classes.toolHeader}>
        <span className={classes.toolLabel}>{tool.label}</span>
        <span className={classes.toolStatus} data-outcome={view.outcome}>
          {ICONS[view.outcome]}
          {view.status}
        </span>
      </div>
      {summary ? (
        <UntrustedText
          text={summary}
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
      {view.outcome === "done" || entries.length > 0 ? (
        <details className={classes.toolDetails}>
          <summary>
            Details<VisuallyHidden> of {tool.label}</VisuallyHidden>
          </summary>
          {entries.length > 0 ? (
            <dl className={classes.argList}>
              {entries.map((entry) => (
                <div key={entry.name} className={classes.argRow}>
                  <dt>{entry.name}</dt>
                  <dd>
                    <UntrustedText text={entry.value} as="span" />
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}
          {view.outcome === "done" ? (
            <>
              <p className={classes.resultLabel}>Result (text from the tool, shown as is)</p>
              <UntrustedText text={view.text} as="div" className={classes.toolResult} />
            </>
          ) : null}
        </details>
      ) : null}
    </li>
  );
}

export interface ToolUseListProps {
  tools: ToolUse[];
  /** Applies to tools without a result: is the answer waiting for approval, or still running? */
  context?: ToolResultContext;
}

export function ToolUseList({ tools, context = {} }: ToolUseListProps) {
  if (tools.length === 0) return null;
  return (
    <div className={classes.tools}>
      <p className={classes.toolsHeading}>
        {tools.length === 1 ? "Tool used" : `Tools used (${tools.length})`}
      </p>
      <ul className={classes.toolList} aria-label="Tools used for this answer">
        {tools.map((tool, index) => (
          <ToolUseItem key={`${tool.name}-${index}`} tool={tool} context={context} />
        ))}
      </ul>
    </div>
  );
}
