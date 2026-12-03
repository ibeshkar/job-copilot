// What: what the page shows when the last action on the job did not finish.
// Why: the user must see WHICH step failed, that the finished steps are saved, and how to go
//      on — with the recovery beside the step that needs it. The steps and the failed step come
//      from the snapshot (`last_failure`), so the same panel appears after a browser refresh or
//      a server restart, without asking the run again.
//      Retry sits inside the failed step only when the server says retrying can help. When it
//      can't (a rejected key, a blocked input), the explanation says what to change first.
// Used by: WorkspaceView.

"use client";

import { Button } from "@mantine/core";
import { useMemo } from "react";

import { LinkButton, RunProgress } from "@/components";

import { explainFailure } from "./errors";
import { failureAsRun, formatDateTime, recoveryAction, type RecoveryAction } from "./model";
import { RequestError } from "./parts";
import type { AllowedActions, FailureInfo } from "./types";
import classes from "./workspace.module.css";

export interface FailurePanelProps {
  failure: FailureInfo;
  can: Pick<AllowedActions, "retry" | "restart">;
  /** Start the recovery the server names (continue the run, or run the analysis again). */
  onRecover: (kind: RecoveryAction["kind"]) => void;
  recovering: boolean;
  /** Why the recovery request itself was refused, if it was. */
  error: unknown;
}

export function FailurePanel({ failure, can, onRecover, recovering, error }: FailurePanelProps) {
  const run = useMemo(() => failureAsRun(failure), [failure]);
  const explanation = explainFailure(failure.error_code);
  const action = recoveryAction(failure, can);
  const besideStep = action !== null && failure.retryable;
  const stoppedAt = formatDateTime(failure.failed_at);

  return (
    <div data-testid="failure-panel" data-error-code={failure.error_code}>
      <RunProgress
        run={run}
        title={explanation.title}
        onRetry={besideStep && action ? () => onRecover(action.kind) : undefined}
        retrying={recovering}
        retryLabel={action?.label}
      >
        <div className={classes.failureNote}>
          <p>{explanation.advice}</p>
          {failure.retry_action === "resubmit" ? (
            <p>
              <strong>Your review is still open.</strong> Nothing was applied: send your decision
              again in the form below.
            </p>
          ) : null}
          {besideStep && failure.retry_safe ? (
            <p>Continuing picks up at this step. Nothing runs or is saved twice.</p>
          ) : null}
          {action && !besideStep && action.kind === "retry" ? (
            <>
              <p>
                Trying again unchanged is unlikely to help. Fix the cause first, then use the button
                below.
              </p>
              <Button
                variant="default"
                size="xs"
                onClick={() => onRecover(action.kind)}
                loading={recovering}
              >
                {action.label}
              </Button>
            </>
          ) : null}
          {action && !besideStep && action.kind === "restart" ? (
            <p>
              Running the same posting again is unlikely to help. Check it below; “{action.label}”
              runs the analysis from the first step.
            </p>
          ) : null}
          {explanation.fix ? (
            <LinkButton href={explanation.fix.href} variant="default" size="xs">
              {explanation.fix.label}
            </LinkButton>
          ) : null}
          {stoppedAt ? <p className={classes.muted}>Stopped {stoppedAt}.</p> : null}
          <RequestError error={error} title="Couldn't continue" />
        </div>
      </RunProgress>
    </div>
  );
}
