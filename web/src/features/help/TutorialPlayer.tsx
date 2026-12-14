// What: the guided tutorials: the list on the left (title, duration or progress, selected
//       state) and the player on the right (title, "Step N of M", progress bar, the step, the
//       practice card, Back / Next / Done, "Open {page} ↗" and Restart).
// Why: the Help mockup (docs/design/reference/06-help.png). Progress per tutorial is kept in
//      this browser under the user's draft keys (cleared at sign-out); the practice is local
//      only (Practice.tsx). The instruction for the ringed control, and what happened after
//      it, are announced through one polite live region; there is no drawn pointer.
// Used by: HelpView.tsx.

"use client";

import { Button, Progress } from "@mantine/core";
import {
  IconArrowUpRight,
  IconBulb,
  IconCheck,
  IconCircleCheck,
  IconRefresh,
} from "@tabler/icons-react";
import { useState } from "react";

import { Icon, LinkButton } from "@/components";
import { draftKey, useUser } from "@/hooks";
import { useStoredValue, writeStored } from "@/lib/browser-storage";

import classes from "./help.module.css";
import { Practice } from "./Practice";
import {
  parseProgress,
  progressLabel,
  type ProgressMap,
  type Tutorial,
  type TutorialId,
} from "./tutorials";

export const PRACTICE_NOTE = "Practice changes won't affect your board.";

function useTutorialProgress(): [ProgressMap, (next: ProgressMap) => void] {
  const user = useUser();
  const key = draftKey({ userId: user.id, resource: "help:tutorials", revision: 1 });
  const progress = parseProgress(useStoredValue("local", key));
  return [progress, (next) => void writeStored("local", key, JSON.stringify(next))];
}

export function TutorialList({
  tutorials,
  selected,
  progress,
  onSelect,
}: {
  tutorials: readonly Tutorial[];
  selected: TutorialId;
  progress: ProgressMap;
  onSelect: (id: TutorialId) => void;
}) {
  return (
    <nav className={classes.tutorialNav} aria-labelledby="tutorials-heading">
      <h2 id="tutorials-heading" className={classes.panelTitle}>
        Guided tutorials
      </h2>
      {tutorials.length === 0 ? (
        <p className={classes.muted}>No tutorial matches your search.</p>
      ) : (
        <ul className={classes.tutorialList}>
          {tutorials.map((tutorial) => {
            const state = progress[tutorial.id];
            const current = tutorial.id === selected;
            return (
              <li key={tutorial.id}>
                <button
                  type="button"
                  className={classes.tutorialItem}
                  aria-current={current ? "step" : undefined}
                  data-testid="tutorial-item"
                  onClick={() => onSelect(tutorial.id)}
                >
                  <Icon icon={tutorial.icon} size={22} className={classes.tutorialIcon} />
                  <span className={classes.tutorialText}>
                    <span className={classes.tutorialTitle}>{tutorial.title}</span>
                    <span className={classes.tutorialMeta} data-done={state?.finished || undefined}>
                      {state?.finished ? <Icon icon={IconCircleCheck} size={14} /> : null}
                      {progressLabel(tutorial, state)}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </nav>
  );
}

export function TutorialPlayer({
  tutorial,
  progress,
  onProgress,
}: {
  tutorial: Tutorial;
  progress: ProgressMap;
  onProgress: (next: ProgressMap) => void;
}) {
  const state = progress[tutorial.id] ?? { step: 0, finished: false };
  const step = state.step;
  const total = tutorial.steps.length;
  const current = tutorial.steps[step]!;
  const last = step === total - 1;
  // Practice is in memory: a new key starts it again (Restart, another tutorial).
  const [round, setRound] = useState(0);
  const [doneSteps, setDoneSteps] = useState<ReadonlySet<string>>(new Set());
  const stepKey = `${tutorial.id}:${round}:${step}`;
  const done = doneSteps.has(stepKey);

  const save = (next: { step: number; finished: boolean }): void =>
    onProgress({ ...progress, [tutorial.id]: next });

  const announcement = state.finished
    ? `Tutorial finished. Open ${tutorial.page.label} to do it for real, or restart the practice.`
    : done && current.doneText
      ? current.doneText
      : current.instruction;

  return (
    <section
      className={classes.player}
      aria-labelledby="tutorial-title"
      data-testid="tutorial-player"
      data-tutorial={tutorial.id}
    >
      <div className={classes.playerHead}>
        <h2 id="tutorial-title" className={classes.playerTitle}>
          {tutorial.title}
        </h2>
        <span className={classes.stepCount} data-numeric data-testid="tutorial-step">
          Step {step + 1} of <strong>{total}</strong>
        </span>
      </div>
      <Progress
        value={((step + 1) / total) * 100}
        size="md"
        radius="xl"
        aria-label={`${tutorial.title}: step ${step + 1} of ${total}`}
      />
      <div className={classes.stepBody}>
        <h3 className={classes.stepHeading}>{current.heading}</h3>
        <p className={classes.stepText}>{current.text}</p>
      </div>

      <div className={classes.practice} data-testid="practice-card">
        <span className={classes.practiceBadge}>Practice mode</span>
        <Practice
          key={`${tutorial.id}:${round}`}
          tutorial={tutorial.id}
          step={step}
          onDone={(doneStep) =>
            setDoneSteps((before) => new Set(before).add(`${tutorial.id}:${round}:${doneStep}`))
          }
        />
      </div>
      <p
        className={classes.announce}
        role="status"
        aria-live="polite"
        data-testid="practice-status"
      >
        {done || state.finished ? <Icon icon={IconCheck} size={16} /> : null}
        {announcement}
      </p>
      <p className={classes.practiceNote}>
        <Icon icon={IconBulb} size={20} />
        {PRACTICE_NOTE}
      </p>

      <div className={classes.playerActions}>
        <div className={classes.playerActionsStart}>
          {step > 0 ? (
            <Button variant="default" onClick={() => save({ step: step - 1, finished: false })}>
              Back
            </Button>
          ) : null}
          {step > 0 || state.finished ? (
            <Button
              variant="subtle"
              leftSection={<Icon icon={IconRefresh} size={16} />}
              onClick={() => {
                setRound((value) => value + 1);
                save({ step: 0, finished: false });
              }}
            >
              Restart
            </Button>
          ) : null}
        </div>
        <div className={classes.playerActionsEnd}>
          {last ? (
            <LinkButton
              href={tutorial.page.href}
              variant={state.finished ? "filled" : "default"}
              rightSection={<Icon icon={IconArrowUpRight} size={16} />}
            >
              Open {tutorial.page.label}
            </LinkButton>
          ) : null}
          {last ? (
            state.finished ? null : (
              <Button
                onClick={() => save({ step, finished: true })}
                aria-label={`Done: ${tutorial.title}`}
              >
                Done
              </Button>
            )
          ) : (
            <Button onClick={() => save({ step: step + 1, finished: false })}>Next</Button>
          )}
        </div>
      </div>
    </section>
  );
}

export { useTutorialProgress };
