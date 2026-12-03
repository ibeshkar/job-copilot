// What: the first-run sequence at /welcome: profile → CV and documents → writing preferences
//       → first job. One step on screen, each saved on its own.
// Why: a new user must be able to supply a CV and a job posting and know what happens next.
//      Which steps are done comes from the server (GET /profile/onboarding and the board), the
//      step on screen from the URL (`?step=`): a refresh, the Back button or another device
//      continue where the user was. Nothing here redirects on its own.
// Used by: src/app/(app)/welcome/page.tsx.

"use client";

import { Button, Skeleton, Stack, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";

import { ErrorAlert, LinkButton, PageHeader } from "@/components";
import type { ApiError, AuthStatus } from "@/lib/api";

import { AddJobForm } from "../board/AddJobForm";
import { boardKeys, fetchBoard, type Board } from "../board/api";

import {
  fetchAuthStatus,
  fetchDemoPersona,
  fetchIndexStatus,
  fetchOnboarding,
  fetchProfileState,
  onboardingKeys,
  type DemoPersona,
  type IndexStatus,
  type OnboardingStatus,
  type ProfileState,
} from "./api";
import { DocumentsPanel } from "./DocumentsPanel";
import { fingerprint } from "./lists";
import { PreferencesForm } from "./PreferencesForm";
import { ProfileForm } from "./ProfileForm";
import { SamplePersonaPanel } from "./SamplePersonaPanel";
import {
  resolveView,
  stepAfter,
  welcomeHref,
  wizardSteps,
  type WizardStep,
  type WizardStepId,
  type WizardView,
} from "./steps";
import classes from "./welcome.module.css";

function stateWord(step: WizardStep): string {
  if (step.done) return "Done";
  return step.required ? "To do" : "Optional";
}

function StepNav({ steps, current }: { steps: WizardStep[]; current: WizardView }) {
  return (
    <nav aria-label="Setup steps">
      <ol className={classes.steps}>
        {steps.map((step) => (
          <li key={step.id}>
            <Link
              href={welcomeHref(step.id)}
              className={classes.stepLink}
              aria-current={step.id === current ? "step" : undefined}
              data-testid={`step-${step.id}`}
              data-done={step.done}
            >
              <span className={classes.stepNumber} data-done={step.done} aria-hidden="true">
                {step.number}
              </span>
              <span className={classes.stepText}>
                <span className={classes.stepLabel}>{step.label}</span>
                <span className={classes.stepState}>{stateWord(step)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </nav>
  );
}

const LEADS: Record<WizardStepId, string> = {
  profile:
    "Who you are and what you are looking for. Job-Copilot uses it to judge a posting (seniority, location, languages) and to put your name and contact details on drafts.",
  documents:
    "Your CV and anything else that shows your work. Every claim in a fit analysis or a draft must be backed by a passage from these files, so nothing is invented about you.",
  preferences:
    "How cover letters should sound. You can skip this step: the defaults are a friendly tone and a medium length, in the language of the posting.",
  job: "Paste a job posting you are interested in. It becomes a card on your board.",
};

const NEXT: Record<WizardStepId, string> = {
  profile: "Next: add your CV. Saving does not send anything to an AI service.",
  documents:
    "Next: writing preferences. Your files are read and indexed in the background; you can go on while that runs.",
  preferences: "Next: add your first job.",
  job: "",
};

export function WelcomeView() {
  const router = useRouter();
  const requested = useSearchParams().get("step");

  const status = useQuery<OnboardingStatus, ApiError>({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });
  const board = useQuery<Board, ApiError>({
    queryKey: boardKeys.board,
    queryFn: ({ signal }) => fetchBoard(signal),
  });
  const profile = useQuery<ProfileState, ApiError>({
    queryKey: onboardingKeys.profile,
    queryFn: ({ signal }) => fetchProfileState(signal),
  });
  const auth = useQuery<AuthStatus, ApiError>({
    queryKey: onboardingKeys.auth,
    queryFn: ({ signal }) => fetchAuthStatus(signal),
    staleTime: 5 * 60_000,
  });
  const index = useQuery<IndexStatus, ApiError>({
    queryKey: onboardingKeys.index,
    queryFn: ({ signal }) => fetchIndexStatus(signal),
  });
  const sampleAvailable = status.data?.demo_available ?? false;
  const demo = useQuery<DemoPersona, ApiError>({
    queryKey: onboardingKeys.demo,
    queryFn: ({ signal }) => fetchDemoPersona(signal),
    enabled: sampleAvailable,
    staleTime: Infinity,
  });

  const steps = status.data ? wizardSteps(status.data, board.data?.total ?? 0) : [];
  const view: WizardView | null = status.data && board.data ? resolveView(steps, requested) : null;

  // After a step change, move focus to the new step's heading (not on the first render).
  const headingRef = useRef<HTMLHeadingElement>(null);
  const previousView = useRef<WizardView | null>(null);
  useEffect(() => {
    if (view === null) return;
    if (previousView.current !== null && previousView.current !== view) {
      headingRef.current?.focus();
    }
    previousView.current = view;
  }, [view]);

  const go = (step: WizardStepId | null): void => {
    router.push(step ? welcomeHref(step) : welcomeHref());
  };

  const header = (
    <PageHeader
      title="Get started"
      description="Four short steps: who you are, your CV, how you like to write, and your first job. Each step is saved on its own, so you can stop and continue later."
    />
  );

  const loadError = status.error ?? board.error ?? profile.error;
  if (loadError) {
    return (
      <>
        {header}
        <ErrorAlert
          error={loadError}
          title="Couldn't load your setup"
          onRetry={() => {
            void status.refetch();
            void board.refetch();
            void profile.refetch();
          }}
          retrying={status.isFetching || board.isFetching || profile.isFetching}
        />
      </>
    );
  }

  if (view === null || !status.data || !profile.data) {
    return (
      <>
        {header}
        <Stack gap="md" role="status" aria-label="Loading your setup" maw="46rem">
          <Skeleton height={56} />
          <Skeleton height={280} />
        </Stack>
      </>
    );
  }

  const current = view === "summary" ? null : (steps.find((step) => step.id === view) ?? null);
  const following = current ? stepAfter(current.id) : null;
  const jobCount = board.data?.total ?? 0;

  return (
    <>
      {header}
      <StepNav steps={steps} current={view} />

      {sampleAvailable && !status.data.is_ready ? (
        <SamplePersonaPanel
          latestRun={index.data?.latest_run}
          showProgress={view !== "documents"}
          offline={auth.data?.offline_mode ?? false}
        />
      ) : null}

      {current ? (
        <section className={classes.panel} aria-labelledby="welcome-step-title">
          <Title
            order={2}
            id="welcome-step-title"
            className={classes.panelTitle}
            ref={headingRef}
            tabIndex={-1}
          >
            Step {current.number} of {steps.length}: {current.label}
          </Title>
          <p className={classes.lead}>{LEADS[current.id]}</p>

          {current.id === "profile" ? (
            <ProfileForm
              key={fingerprint(profile.data.profile)}
              state={profile.data}
              submitLabel="Save and continue"
              draftResource="welcome:profile"
              sample={profile.data.profile ? null : (demo.data?.profile ?? null)}
              onSaved={() => go("documents")}
            />
          ) : null}

          {current.id === "documents" ? <DocumentsPanel sampleAvailable={sampleAvailable} /> : null}

          {current.id === "preferences" ? (
            <PreferencesForm
              key={fingerprint(profile.data.preferences)}
              preferences={profile.data.preferences}
              submitLabel="Save and continue"
              draftResource="welcome:preferences"
              onSaved={() => go("job")}
              secondaryAction={
                <Button variant="default" onClick={() => go("job")}>
                  {status.data.has_preferences ? "Continue without changes" : "Keep the defaults"}
                </Button>
              }
            />
          ) : null}

          {current.id === "job" ? (
            <Stack gap="md">
              {!status.data.is_ready ? (
                <div className={classes.note} role="note">
                  <Text size="sm">
                    You can save a job now, but its fit analysis stays locked until{" "}
                    {!status.data.has_profile ? (
                      <Link href={welcomeHref("profile")}>your profile</Link>
                    ) : null}
                    {!status.data.has_profile && !status.data.has_documents ? " and " : null}
                    {!status.data.has_documents ? (
                      <Link href={welcomeHref("documents")}>at least one document</Link>
                    ) : null}{" "}
                    {!status.data.has_profile && !status.data.has_documents ? "exist" : "exists"}.
                  </Text>
                </div>
              ) : null}
              {jobCount > 0 ? (
                <Text size="sm" role="status">
                  You already have {jobCount} {jobCount === 1 ? "job" : "jobs"} on{" "}
                  <Link href="/board">your board</Link>. You can add another one here.
                </Text>
              ) : null}
              <AddJobForm
                draftResource="welcome:add-job"
                submitLabel="Add job and open it"
                onCreated={(job) => router.push(`/board/${job.id}`)}
              />
            </Stack>
          ) : null}

          {current.id === "documents" ? (
            <div className={classes.footer}>
              <p className={classes.next}>{NEXT.documents}</p>
              <Button onClick={() => go("preferences")} data-testid="documents-continue">
                {status.data.has_documents ? "Continue" : "Continue without documents"}
              </Button>
            </div>
          ) : following && NEXT[current.id] ? (
            <div className={classes.footer}>
              <p className={classes.next}>{NEXT[current.id]}</p>
            </div>
          ) : null}
        </section>
      ) : (
        <section className={classes.panel} aria-labelledby="welcome-step-title">
          <Title
            order={2}
            id="welcome-step-title"
            className={classes.panelTitle}
            ref={headingRef}
            tabIndex={-1}
          >
            You&apos;re all set
          </Title>
          <p className={classes.lead}>
            Everything Job-Copilot needs is saved. Open a job on your board to analyse its fit, or
            change any step below.
          </p>
          <ul className={classes.summaryList}>
            {steps.map((step) => (
              <li key={step.id} className={classes.summaryItem}>
                <span>
                  <strong>{step.label}</strong>
                  <Text span size="sm" c="dimmed">
                    {" "}
                    · {step.detail}
                  </Text>
                </span>
                <LinkButton
                  href={welcomeHref(step.id)}
                  variant="subtle"
                  size="compact-sm"
                  aria-label={`${step.id === "job" ? "Add another job" : `Change ${step.label.toLowerCase()}`}`}
                >
                  {step.id === "job" ? "Add another" : "Change"}
                </LinkButton>
              </li>
            ))}
          </ul>
          <LinkButton href="/board">Go to your board</LinkButton>
        </section>
      )}
    </>
  );
}
