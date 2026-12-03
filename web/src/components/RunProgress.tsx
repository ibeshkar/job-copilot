// What: shows a background run as a live list of steps.
// Why: slow actions must show what is happening, keep what already finished when something
//      fails, and put the failure message and Retry beside the step that failed.
//      - The list is an `aria-live="polite"` region: new steps are announced without stealing
//        focus.
//      - Retry appears only when the server says the failure is `retryable` and the page
//        passed `onRetry`.
//      - Finished steps stay visible after a failure or an interruption.
// Used with: useTrackedRun + useStartRun (web/README.md, "Start and follow a run").

"use client";

import { Button, Title, VisuallyHidden } from "@mantine/core";
import {
  IconAlertTriangle,
  IconCheck,
  IconClock,
  IconLoader2,
  IconPlayerPause,
} from "@tabler/icons-react";
import { useMemo, type ReactNode } from "react";

import type { ApiError, Run } from "@/lib/api";
import { deriveSteps, type RunStep, type StepState } from "@/lib/runs/steps";
import { workflowStateForRun } from "@/theme/status";

import classes from "./RunProgress.module.css";
import { StatusBadge } from "./StatusBadge";

export interface RunProgressProps {
  /** The run to show (from `useTrackedRun().run`). Renders nothing when null. */
  run: Run | null | undefined;
  /** What the run does, e.g. "Analysing fit". Shown as the heading. */
  title: string;
  /** Called by the Retry button (start a new run with `useStartRun().start`). */
  onRetry?: () => void;
  /** True while the retry's start request is in flight. */
  retrying?: boolean;
  retryLabel?: string;
  /** The last polling failure (`useTrackedRun().pollError`); shown as a quiet note. */
  pollError?: ApiError | null;
  /** Render nothing once the run succeeded (the page shows the result instead). */
  hideWhenSucceeded?: boolean;
  /** Heading level of the title. Default 2. */
  headingLevel?: 2 | 3 | 4;
  /** Extra content under the steps, e.g. a link to the result. */
  children?: ReactNode;
}

const STATE_WORDS: Record<StepState, string> = {
  done: "Done",
  running: "In progress",
  waiting: "Waiting",
  failed: "Failed",
  interrupted: "Interrupted",
};

function StepIcon({ state }: { state: StepState }) {
  switch (state) {
    case "done":
      return <IconCheck size={16} aria-hidden="true" />;
    case "running":
      return <IconLoader2 size={16} className={classes.spinner} aria-hidden="true" />;
    case "waiting":
      return <IconClock size={16} aria-hidden="true" />;
    case "failed":
      return <IconAlertTriangle size={16} aria-hidden="true" />;
    case "interrupted":
      return <IconPlayerPause size={16} aria-hidden="true" />;
  }
}

function Step({
  step,
  canRetry,
  onRetry,
  retrying,
  retryLabel,
}: {
  step: RunStep;
  canRetry: boolean;
  onRetry?: () => void;
  retrying: boolean;
  retryLabel: string;
}) {
  const failed = step.state === "failed" || step.state === "interrupted";
  return (
    <li className={classes.step} data-state={step.state}>
      <span className={classes.icon}>
        <StepIcon state={step.state} />
      </span>
      <div>
        <span className={classes.label}>
          <VisuallyHidden>{STATE_WORDS[step.state]}: </VisuallyHidden>
          {step.label}
        </span>
        {failed ? (
          <div className={classes.failure} data-testid="run-failure">
            <p className={classes.failureMessage}>{step.error}</p>
            {canRetry && onRetry ? (
              <Button variant="default" size="xs" onClick={onRetry} loading={retrying}>
                {retryLabel}
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    </li>
  );
}

export function RunProgress({
  run,
  title,
  onRetry,
  retrying = false,
  retryLabel = "Retry",
  pollError = null,
  hideWhenSucceeded = false,
  headingLevel = 2,
  children,
}: RunProgressProps) {
  const steps = useMemo(() => (run ? deriveSteps(run) : []), [run]);
  if (!run) return null;
  if (hideWhenSucceeded && run.status === "succeeded") return null;

  const active = run.status === "queued" || run.status === "running";

  return (
    <section
      className={classes.root}
      aria-label={title}
      aria-busy={active}
      data-run-id={run.id}
      data-run-status={run.status}
    >
      <div className={classes.header}>
        <Title order={headingLevel} size="h4" className={classes.title}>
          {title}
        </Title>
        <StatusBadge kind="workflow" value={workflowStateForRun(run.status)} />
      </div>
      <ol className={classes.steps} aria-live="polite" aria-relevant="additions text">
        {steps.map((step) => (
          <Step
            key={step.key}
            step={step}
            canRetry={run.retryable}
            onRetry={onRetry}
            retrying={retrying}
            retryLabel={retryLabel}
          />
        ))}
      </ol>
      {active && pollError ? (
        <p className={classes.note} role="status">
          Can&apos;t check the progress right now. Still trying — the work continues on the server.
        </p>
      ) : null}
      {children}
    </section>
  );
}
