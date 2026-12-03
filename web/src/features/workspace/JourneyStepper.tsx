// What: the journey of one application as five steps — Posting → Fit review → Your claims →
//       Draft → Approved — with where the user is and what happens next.
// Why: the workflow pauses three times for the user; the stepper says at a glance which
//      pause this is. A step that has something to show is a button that opens its section,
//      so finished work (the fit, the claims) stays one click away.

"use client";

import { VisuallyHidden } from "@mantine/core";
import { IconCheck } from "@tabler/icons-react";

import classes from "./JourneyStepper.module.css";
import { sectionOf, type JourneyStep, type StepKey } from "./model";

export interface JourneyStepperProps {
  steps: readonly JourneyStep[];
  /** The section that is open below. */
  shown: Exclude<StepKey, "approved">;
  onSelect: (step: StepKey) => void;
  /** One sentence: what happens next. */
  hint: string;
}

const STATE_WORDS: Record<JourneyStep["state"], string> = {
  done: "done",
  current: "you are here",
  upcoming: "not reached yet",
};

export function JourneyStepper({ steps, shown, onSelect, hint }: JourneyStepperProps) {
  return (
    <nav className={classes.root} aria-label="Application steps">
      <ol className={classes.steps}>
        {steps.map((step, index) => {
          const isShown = sectionOf(step.key) === shown;
          return (
            <li
              key={step.key}
              className={classes.step}
              data-state={step.state}
              data-step={step.key}
              data-shown={isShown ? "true" : undefined}
            >
              <button
                type="button"
                className={classes.button}
                onClick={() => onSelect(step.key)}
                disabled={!step.available}
                aria-current={step.state === "current" ? "step" : undefined}
              >
                <span className={classes.marker} aria-hidden="true">
                  {step.state === "done" ? <IconCheck size={14} /> : index + 1}
                </span>
                <span className={classes.label}>
                  <VisuallyHidden>Step {index + 1}: </VisuallyHidden>
                  {step.label}
                  <VisuallyHidden>
                    {`, ${STATE_WORDS[step.state]}`}
                    {isShown ? ", shown below" : ""}
                  </VisuallyHidden>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <p className={classes.hint} data-testid="next-hint">
        {hint}
      </p>
    </nav>
  );
}
