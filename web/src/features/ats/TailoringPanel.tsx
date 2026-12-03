// What: the optional "Tailor to a job" view: pick a job from the board, compare, and answer
//       one question per skill the posting names and the CV lacks.
// Why: a skill must never appear in a CV because a posting asked for it. The only way in
//      is: the user says "yes" (which creates a pending edit, shown right there) and then
//      accepts that edit. "No" adds nothing. The comparison itself changes nothing.

"use client";

import { Button, Loader, NativeSelect, TextInput, Title } from "@mantine/core";
import { IconShieldCheck } from "@tabler/icons-react";
import { useState } from "react";

import { EmptyState, ErrorAlert, LinkButton, UntrustedText } from "@/components";

import { useAnswerTailoringQuestion, useBoardJobs, useCvTailoring } from "./api";
import classes from "./ats.module.css";
import { SuggestionCard } from "./EditsPanel";
import { jobLabel, plural, preselectJob, type JobPreselection } from "./model";
import { Notice } from "./Notice";
import { ToneBadge } from "./ToneBadge";
import type { CvReview, CvSuggestion, CvTailoring, CvTailoringQuestion } from "./types";

const JOBS_PATH = "/jobs";

function TermList({ label, terms }: { label: string; terms: readonly string[] }) {
  if (terms.length === 0) return null;
  return (
    <div>
      <p className={classes.note}>{label}</p>
      <ul className={classes.chips} aria-label={label}>
        {terms.map((term) => (
          <li key={term} className={classes.chip}>
            <UntrustedText as="span" text={term} preserveLineBreaks={false} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export interface TailoringQuestionCardProps {
  question: CvTailoringQuestion;
  documentId: number;
  /** The pending/accepted/rejected edit a "yes" created, when the review already lists it. */
  suggestion: CvSuggestion | null;
}

export function TailoringQuestionCard({
  question,
  documentId,
  suggestion,
}: TailoringQuestionCardProps) {
  const [detail, setDetail] = useState("");
  const answer = useAnswerTailoringQuestion(documentId, question.job_id);
  const send = (hasExperience: boolean): void =>
    answer.mutate({ questionId: question.id, hasExperience, detail: hasExperience ? detail : "" });

  return (
    <fieldset
      className={classes.question}
      data-question={question.term}
      data-status={question.status}
    >
      <legend>
        <UntrustedText as="span" text={question.term} preserveLineBreaks={false} />
      </legend>
      <div className={classes.questionBody}>
        <UntrustedText text={question.question} className={classes.note} />
        <TextInput
          label={`Where did you use ${question.term}? (optional)`}
          description="Stored with your confirmed fact if you answer yes."
          value={detail}
          onChange={(event) => setDetail(event.currentTarget.value)}
          maxLength={400}
          disabled={answer.isPending}
        />
        <div className={classes.actions}>
          <Button
            variant={question.status === "confirmed" ? "light" : "default"}
            aria-pressed={question.status === "confirmed"}
            onClick={() => send(true)}
            disabled={answer.isPending}
          >
            Yes, I have experience with {question.term}
          </Button>
          <Button
            variant={question.status === "denied" ? "light" : "default"}
            aria-pressed={question.status === "denied"}
            onClick={() => send(false)}
            disabled={answer.isPending}
          >
            No, leave {question.term} out
          </Button>
        </div>
        <p className={classes.statusLine} role="status">
          {question.status === "open"
            ? "Not answered. Nothing was added to your CV."
            : question.status === "denied"
              ? "You said no. Nothing was added to your CV."
              : "You said yes. That created the edit below. It is not in your CV until you accept it, and you can reject it."}
        </p>
        <ErrorAlert error={answer.error} title="Your answer was not saved" />
        {question.status === "confirmed" ? (
          suggestion ? (
            <SuggestionCard suggestion={suggestion} documentId={documentId} headingLevel={4} />
          ) : (
            <p className={classes.note}>The edit is listed under Edits.</p>
          )
        ) : null}
      </div>
    </fieldset>
  );
}

function TailoringResult({ tailoring, review }: { tailoring: CvTailoring; review: CvReview }) {
  const open = tailoring.questions.filter((question) => question.status === "open").length;
  return (
    <section
      className={classes.section}
      aria-labelledby="ats-tailoring-result"
      data-testid="ats-tailoring-result"
    >
      <Title order={2} size="h3" id="ats-tailoring-result" className={classes.sectionTitle}>
        Compared with:{" "}
        <UntrustedText
          as="span"
          text={jobLabel({ title: tailoring.job_title, company: tailoring.job_company })}
          preserveLineBreaks={false}
        />
      </Title>
      <p className={classes.note}>{tailoring.note}</p>
      {tailoring.terms_source === "none" ? (
        <p className={classes.note}>
          No listed skill term was found in this job&apos;s posting text, so there is nothing to
          ask.
        </p>
      ) : null}
      <TermList label="Named in the posting and already in your CV" terms={tailoring.in_cv} />
      <TermList
        label="Named in the posting and confirmed by you earlier"
        terms={tailoring.confirmed_earlier}
      />
      {tailoring.questions.length > 0 ? (
        <>
          <Title order={3} size="h4" className={classes.sectionTitle}>
            Skills the posting names and your CV does not
          </Title>
          <p className={classes.lead}>
            {plural(tailoring.questions.length, "question")}, {open} not answered. Answer only what
            is true: these become claims in your CV.
          </p>
          <ul className={classes.plainList} aria-label="Questions about missing skills">
            {tailoring.questions.map((question) => (
              <li key={question.id}>
                <TailoringQuestionCard
                  question={question}
                  documentId={tailoring.document_id}
                  suggestion={
                    review.suggestions.find(
                      (suggestion) => suggestion.id === question.suggestion_id,
                    ) ?? null
                  }
                />
              </li>
            ))}
          </ul>
        </>
      ) : tailoring.terms_source === "posting_text" ? (
        <p className={classes.note}>
          Every listed skill the posting names is already in your CV or your confirmed facts. There
          is nothing to ask.
        </p>
      ) : null}
    </section>
  );
}

function PreselectionNotice({ preselection }: { preselection: JobPreselection }) {
  if (preselection.status !== "unresolved") return null;
  return (
    <Notice
      tone="amber"
      title={
        preselection.reason === "listing"
          ? "This role is not on your board yet"
          : "That job is not on your board"
      }
      data-testid="ats-job-unresolved"
    >
      <div className={classes.section}>
        <span>
          {preselection.reason === "listing"
            ? "Tailoring works with jobs saved to your board. Save the role on the Jobs page first, then come back here."
            : "It may have been deleted. Choose another job below, or save the role on the Jobs page."}
        </span>
        <div className={classes.actions}>
          <LinkButton href={JOBS_PATH} variant="default" size="xs">
            Back to Jobs
          </LinkButton>
        </div>
      </div>
    </Notice>
  );
}

export interface TailoringPanelProps {
  review: CvReview;
  /** `?job=` from the URL: a board job the page was opened for. */
  jobParam: string | null;
  /** `?listing=` from the URL: a discovered listing the page was opened for. */
  listingParam: string | null;
  /** The job the CV is being compared with (kept in the URL so a refresh shows it again). */
  comparedJobId: number | null;
  onCompare: (jobId: number) => void;
}

export function TailoringPanel({
  review,
  jobParam,
  listingParam,
  comparedJobId,
  onCompare,
}: TailoringPanelProps) {
  const documentId = review.document.id;
  const jobs = useBoardJobs();
  const [picked, setPicked] = useState<string | null>(null);
  const tailoring = useCvTailoring(documentId, comparedJobId);

  const preselection: JobPreselection = jobs.data
    ? preselectJob(jobs.data, { job: jobParam, listing: listingParam })
    : { status: "none" };
  const fallback =
    comparedJobId !== null
      ? String(comparedJobId)
      : preselection.status === "resolved"
        ? String(preselection.job.id)
        : "";
  const selected = picked ?? fallback;
  const selectedId = /^\d+$/.test(selected) ? Number(selected) : null;

  return (
    <div className={classes.stack}>
      <section className={classes.section} aria-labelledby="ats-tailor-title">
        <Title order={2} size="h3" id="ats-tailor-title" className={classes.sectionTitle}>
          Optional: tailor this CV to one job
        </Title>
        <p className={classes.lead}>
          This is not about whether your file can be parsed. It compares your CV with the posting of
          one job on your board and lists the skills the posting names that your CV does not.
        </p>
        <Notice
          icon={<IconShieldCheck size={18} aria-hidden="true" />}
          title="Nothing is added silently"
          data-testid="ats-tailoring-rule"
        >
          A missing skill is put to you as a question. “Yes” creates a pending edit that you still
          have to accept and can reject. “No” adds nothing. Comparing changes nothing in your CV.
        </Notice>

        <PreselectionNotice preselection={preselection} />

        {jobs.isPending ? (
          <p className={classes.statusLine} role="status">
            <Loader size="xs" /> Loading your board jobs…
          </p>
        ) : jobs.isError ? (
          <ErrorAlert
            error={jobs.error}
            title="Your board jobs didn't load"
            onRetry={() => void jobs.refetch()}
            retrying={jobs.isFetching}
          />
        ) : jobs.data.length === 0 ? (
          <EmptyState
            headingLevel={3}
            title="No saved jobs yet"
            description="Tailoring compares your CV with a job on your board. Save a role on the Jobs page first."
            action={<LinkButton href={JOBS_PATH}>Go to Jobs</LinkButton>}
          />
        ) : (
          <div className={classes.form}>
            <NativeSelect
              label="Job from your board"
              value={selected}
              onChange={(event) => setPicked(event.currentTarget.value)}
              data={[
                { value: "", label: "Choose a job…" },
                ...jobs.data.map((job) => ({ value: String(job.id), label: jobLabel(job) })),
              ]}
            />
            <div className={classes.actions}>
              <Button
                disabled={selectedId === null}
                loading={tailoring.isFetching && selectedId === comparedJobId}
                onClick={() => {
                  if (selectedId === null) return;
                  if (selectedId === comparedJobId) void tailoring.refetch();
                  else onCompare(selectedId);
                }}
              >
                Compare with this job
              </Button>
              {comparedJobId !== null && preselection.status === "resolved" ? (
                <ToneBadge tone="blue">Opened for this job</ToneBadge>
              ) : null}
            </div>
          </div>
        )}
      </section>

      {comparedJobId !== null ? (
        tailoring.isPending ? (
          <p className={classes.statusLine} role="status">
            <Loader size="xs" /> Comparing your CV with the posting…
          </p>
        ) : tailoring.isError ? (
          <ErrorAlert
            error={tailoring.error}
            title="The comparison didn't work"
            onRetry={() => void tailoring.refetch()}
            retrying={tailoring.isFetching}
          />
        ) : (
          <TailoringResult tailoring={tailoring.data} review={review} />
        )
      ) : null}
    </div>
  );
}
