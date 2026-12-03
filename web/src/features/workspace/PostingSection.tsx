// What: the first step of the journey: the posting, and the button that starts the fit check.
// Why: a new job must make its first action obvious and say what will happen before anything
//      runs (and costs). If the profile or the documents are missing, the check can only fail,
//      so the page says so and links to where to add them instead of offering a dead button.
//      Posting text is untrusted: it is rendered as plain text.
// Used by: WorkspaceView.

"use client";

import { Button } from "@mantine/core";
import { IconPlayerPlay } from "@tabler/icons-react";
import type { Ref } from "react";

import { ErrorAlert, ExternalLink, LinkButton, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import { useOnboardingQuery } from "./api";
import { Notice, RequestError, Section } from "./parts";
import type { JobDetail, PostingView, Snapshot } from "./types";
import classes from "./workspace.module.css";

export interface PostingSectionProps {
  snapshot: Snapshot;
  job: JobDetail | undefined;
  headingRef?: Ref<HTMLHeadingElement>;
  /** A run is working on this job. */
  busy: boolean;
  onStart: (restart: boolean) => void;
  starting: boolean;
  startError: ApiError | null;
}

const FIT_CHECK_STEPS = [
  "Reads the posting and lists what the employer asks for.",
  "Searches your own documents for passages that back each requirement.",
  "Shows every requirement with its evidence — and says plainly where nothing was found.",
  "Stops and waits for you. Nothing is written or sent before you have reviewed the result.",
];

function PostingFacts({ posting }: { posting: PostingView }) {
  const languages = (posting.language_requirements ?? [])
    .map((l) => `${l.language} ${l.level === "unknown" ? "" : l.level}`.trim())
    .join(", ");
  const facts: [string, string | null | undefined][] = [
    ["Location", posting.location],
    ["Remote", posting.remote_policy === "unknown" ? null : posting.remote_policy],
    ["Seniority", posting.seniority === "unknown" ? null : posting.seniority],
    ["Languages", languages || null],
    ["Visa sponsorship", posting.visa_sponsorship === "unknown" ? null : posting.visa_sponsorship],
    ["Salary in the posting", posting.salary_range],
  ];
  const known = facts.filter(([, value]) => Boolean(value));
  return (
    <div className={`${classes.card} ${classes.cardStack}`}>
      <UntrustedText text={posting.summary} className={classes.text} />
      {known.length > 0 ? (
        <dl className={classes.keyValue}>
          {known.map(([label, value]) => (
            <div key={label} style={{ display: "contents" }}>
              <dt>{label}</dt>
              <dd>
                <UntrustedText as="span" text={value} preserveLineBreaks={false} />
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

export function PostingSection({
  snapshot,
  job,
  headingRef,
  busy,
  onStart,
  starting,
  startError,
}: PostingSectionProps) {
  const can = snapshot.can;
  const canStart = Boolean(can?.start);
  const canRestart = Boolean(can?.restart);
  const notStarted = snapshot.stage === "not_started";
  // Only asked while the start button is on screen.
  const onboarding = useOnboardingQuery(notStarted || canRestart);
  const setupMissing = onboarding.data !== undefined && !onboarding.data.is_ready;
  const hasInput = Boolean(job?.raw_text.trim() || job?.url);

  return (
    <Section
      id="posting-heading"
      title={notStarted ? "Check your fit for this job" : "The posting"}
      headingRef={headingRef}
      intro={
        notStarted
          ? "Nothing has run for this job yet. The fit check compares the posting with your own documents."
          : undefined
      }
    >
      {notStarted || canRestart ? (
        <div className={`${classes.card} ${classes.cardStack}`}>
          <h3 className={classes.subheading}>What “Check my fit” does</h3>
          <ol className={classes.bulletList}>
            {FIT_CHECK_STEPS.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          {setupMissing ? (
            <Notice
              tone="amber"
              title="Your profile or documents are missing"
              testId="setup-notice"
            >
              <p>{onboarding.data?.message}</p>
              <LinkButton href="/welcome" variant="default" size="xs">
                Add your profile and documents
              </LinkButton>
            </Notice>
          ) : null}
          {notStarted && job !== undefined && !hasInput ? (
            <Notice tone="amber" title="This job has no posting text">
              <p>Add the job again from the board with the posting&apos;s text or its link.</p>
            </Notice>
          ) : null}
          {snapshot.stage === "failed" && (snapshot.errors ?? []).length > 0 ? (
            <Notice tone="red" title="The last check couldn't use this posting">
              <ul>
                {(snapshot.errors ?? []).map((message) => (
                  <li key={message}>{message}</li>
                ))}
              </ul>
              <p>
                The posting text can&apos;t be changed here. If it is wrong, delete this job
                (Details &amp; notes) and add it again.
              </p>
            </Notice>
          ) : null}
          <div className={classes.actions}>
            {canRestart ? (
              <Button
                onClick={() => onStart(true)}
                loading={starting}
                disabled={busy || setupMissing}
                leftSection={<IconPlayerPlay size={16} aria-hidden="true" />}
              >
                Check again from the start
              </Button>
            ) : (
              <Button
                onClick={() => onStart(false)}
                loading={starting}
                disabled={busy || !canStart || setupMissing}
                leftSection={<IconPlayerPlay size={16} aria-hidden="true" />}
              >
                Check my fit
              </Button>
            )}
          </div>
          <RequestError error={startError} title="Couldn't start the fit check" />
          <ErrorAlert
            error={onboarding.error}
            title="Couldn't check your setup"
            onRetry={() => void onboarding.refetch()}
            retrying={onboarding.isFetching}
          />
        </div>
      ) : null}

      {snapshot.posting ? <PostingFacts posting={snapshot.posting} /> : null}

      {job?.url ? (
        <p className={classes.muted}>
          <ExternalLink href={job.url} showHost>
            Open the original posting
          </ExternalLink>
        </p>
      ) : null}

      {job?.raw_text.trim() ? (
        <details className={classes.details}>
          <summary>Show the posting text as it was added</summary>
          <UntrustedText as="div" text={job.raw_text} className={classes.rawText} />
        </details>
      ) : null}
    </Section>
  );
}
