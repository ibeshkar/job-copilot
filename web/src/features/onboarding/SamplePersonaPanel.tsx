// What: "Use the sample profile and documents": sets up an invented person in one click.
// Why: someone who only wants to look around (and every offline demo) should not have to type
//      a profile and find a CV first. It is a background run: the sample documents are
//      indexed like real ones. A profile that is already saved is kept.
// Used by: WelcomeView.tsx.

"use client";

import { Button, Group, Text, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";

import { ErrorAlert, RunProgress, StatusBadge } from "@/components";
import { useStartRun, useTrackedRun } from "@/hooks";

import {
  DOCUMENTS_RUN_SUBJECT,
  onboardingKeys,
  startSamplePersona,
  type RunOut,
  type UploadReport,
} from "./api";
import classes from "./welcome.module.css";

export interface SamplePersonaPanelProps {
  /** The newest documents run the server knows (GET /documents/index). */
  latestRun?: RunOut | null;
  /** False where another component on screen already shows this run's progress. */
  showProgress?: boolean;
  /** True when the server answers from built-in stand-ins (offline mode). */
  offline: boolean;
}

export function SamplePersonaPanel({
  latestRun = null,
  showProgress = true,
  offline,
}: SamplePersonaPanelProps) {
  const queryClient = useQueryClient();
  const tracked = useTrackedRun<UploadReport>(DOCUMENTS_RUN_SUBJECT, {
    initialRun: latestRun,
    onFinished: () => {
      for (const queryKey of [
        onboardingKeys.status,
        onboardingKeys.profile,
        onboardingKeys.documents,
        onboardingKeys.index,
      ]) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });
  const starter = useStartRun<void, UploadReport>({
    start: (_none, context) => startSamplePersona(context),
    onStarted: tracked.track,
  });
  const personaRun = tracked.run?.kind === "demo_persona" ? tracked.run : null;

  return (
    <section className={classes.quickStart} aria-labelledby="sample-persona-title">
      <Group gap="xs" wrap="wrap">
        <Title order={2} size="h4" id="sample-persona-title" className={classes.quickStartTitle}>
          Just looking around?
        </Title>
        <StatusBadge kind="origin" value="fixture" label="Sample data" />
      </Group>
      <Text size="sm">
        Use the sample profile and documents of an invented job seeker (Alex Novak) and go straight
        to adding a job. A profile you already saved is kept; the sample documents are only added
        while you have none.
        {offline ? " This server runs in offline demo mode, so nothing leaves it." : ""}
      </Text>
      <div>
        <Button
          variant="default"
          onClick={() => starter.start()}
          loading={starter.isStarting}
          disabled={tracked.isActive}
        >
          Use the sample profile and documents
        </Button>
      </div>
      <ErrorAlert error={starter.error} title="The sample data was not set up" />
      {showProgress ? (
        <RunProgress
          run={personaRun}
          title="Setting up the sample profile and documents"
          pollError={tracked.pollError}
          onRetry={() => starter.start()}
          retrying={starter.isStarting}
          hideWhenSucceeded
          headingLevel={3}
        />
      ) : null}
    </section>
  );
}
