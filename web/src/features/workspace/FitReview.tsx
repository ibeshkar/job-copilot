// What: the fit review — the score with its reasons, then every requirement of the posting in
//       one card with its status, the supporting passages from the user's documents (quote +
//       source), and, for a gap, what is missing and the choice the user has.
// Why: the user decides here whether to go on. A requirement, its evidence and its gap must be
//      readable together, and a gap must look like a gap: "Not found in your documents" — the
//      app never fills it in. Requirement text comes from the posting and quotes from uploads,
//      so both are rendered as plain text.
// Used by: WorkspaceView.

"use client";

import { Button, SegmentedControl, Textarea } from "@mantine/core";
import {
  IconAlertTriangle,
  IconArrowRight,
  IconCircleCheck,
  IconCircleDashed,
  IconHelpCircle,
  IconX,
} from "@tabler/icons-react";
import { useMemo, useRef, useState, type ReactNode, type Ref } from "react";

import { ConfirmDialog, EvidenceList, LinkButton, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import fit from "./FitReview.module.css";
import {
  BAND_LABELS,
  countsSummary,
  evidenceIncomplete,
  groupRequirements,
  isGap,
  MATCH_STYLES,
  mustGapsSummary,
  type RequirementFilter,
} from "./model";
import { Notice, RequestError, Section, ToneBadge, type Tone } from "./parts";
import type { FitReviewRequest, FitView, MatchStatus, RequirementFit } from "./types";
import classes from "./workspace.module.css";

export interface FitReviewProps {
  fit: FitView;
  warnings?: readonly string[];
  headingRef?: Ref<HTMLHeadingElement>;
  /** The workflow waits for the user's decision on the fit. */
  pending: boolean;
  /** What the server asks the user to do at this review. */
  instructions?: string;
  /** The decision already taken (continue / add_context / stop), if any. */
  reviewAction?: string | null;
  /** A run is working on this job: decisions are disabled. */
  busy: boolean;
  onDecide: (request: FitReviewRequest) => void;
  deciding: boolean;
  error: ApiError | null;
}

const BAND_TONES: Record<FitView["band"], Tone> = {
  strong: "green",
  partial: "amber",
  weak: "red",
};

const MATCH_ICONS: Record<MatchStatus, ReactNode> = {
  met: <IconCircleCheck size={12} aria-hidden="true" />,
  partial: <IconCircleDashed size={12} aria-hidden="true" />,
  missing: <IconX size={12} aria-hidden="true" />,
  not_assessed: <IconHelpCircle size={12} aria-hidden="true" />,
};

const DECISION_TAKEN: Record<string, string> = {
  continue: "You chose to continue with this job.",
  add_context: "You added information and the fit was checked again.",
  stop: "You stopped here: this job isn't a fit.",
};

interface RequirementCardProps {
  requirement: RequirementFit;
  canAddInformation: boolean;
  onAddInformation: (requirement: RequirementFit) => void;
}

function RequirementCard({
  requirement,
  canAddInformation,
  onAddInformation,
}: RequirementCardProps) {
  const style = MATCH_STYLES[requirement.status];
  const evidence = requirement.evidence ?? [];
  const gap = isGap(requirement);
  return (
    <li
      className={fit.requirement}
      data-status={requirement.status}
      data-requirement-id={requirement.id}
    >
      <div className={fit.requirementHead}>
        <ToneBadge
          tone={style.tone}
          icon={MATCH_ICONS[requirement.status]}
          value={requirement.status}
        >
          {style.label}
        </ToneBadge>
        <span className={fit.importance} data-importance={requirement.importance}>
          {requirement.importance === "must" ? "Must-have" : "Nice-to-have"}
        </span>
        <UntrustedText
          as="span"
          text={requirement.category}
          className={fit.category}
          preserveLineBreaks={false}
        />
      </div>
      <h4 className={fit.requirementText}>
        <UntrustedText as="span" text={requirement.text} preserveLineBreaks={false} />
      </h4>
      {requirement.explanation ? (
        <p className={fit.explanation}>{requirement.explanation}</p>
      ) : null}

      {evidence.length > 0 ? (
        <div className={fit.evidence}>
          <p className={fit.partLabel}>Evidence from your documents</p>
          <EvidenceList
            label={`Evidence for: ${requirement.text}`}
            lineClamp={4}
            items={evidence.map((item) => ({
              id: item.chunk_id,
              source: item.doc_name,
              snippet: item.snippet,
              relevance: item.relevance,
            }))}
          />
        </div>
      ) : null}

      {gap ? (
        <div className={fit.gap} data-testid="gap">
          <p className={fit.gapTitle}>
            <IconAlertTriangle size={16} aria-hidden="true" />
            {requirement.status === "missing"
              ? "Not found in your documents"
              : "Only partly covered by your documents"}
          </p>
          {requirement.honest_positioning ? (
            <p className={fit.gapText}>
              <strong>An honest way to address it:</strong> {requirement.honest_positioning}
            </p>
          ) : null}
          {canAddInformation ? (
            <div className={fit.gapChoice}>
              <Button
                variant="default"
                size="xs"
                onClick={() => onAddInformation(requirement)}
                aria-label={`Tell us about it: ${requirement.text}`}
              >
                Tell us about it
              </Button>
              <span>
                or continue without it — it stays a gap and is never claimed in your letter.
              </span>
            </div>
          ) : (
            <p className={fit.gapText}>It stays a gap: it is never claimed in your letter.</p>
          )}
        </div>
      ) : null}

      {requirement.status === "not_assessed" ? (
        <p className={classes.muted}>This requirement was not assessed.</p>
      ) : null}
    </li>
  );
}

export function FitReview({
  fit: view,
  warnings = [],
  headingRef,
  pending,
  instructions,
  reviewAction,
  busy,
  onDecide,
  deciding,
  error,
}: FitReviewProps) {
  const [filter, setFilter] = useState<RequirementFilter>("all");
  const [addOpen, setAddOpen] = useState(false);
  const [context, setContext] = useState("");
  const [confirmStop, setConfirmStop] = useState(false);
  const contextRef = useRef<HTMLTextAreaElement>(null);

  const groups = useMemo(() => groupRequirements(view, filter), [view, filter]);
  const gapCount = useMemo(() => view.requirements.filter(isGap).length, [view.requirements]);
  const mustGaps = mustGapsSummary(view);
  const blocking = view.red_flags.filter((flag) => flag.blocking);
  const otherFlags = view.red_flags.filter((flag) => !flag.blocking);
  const canDecide = pending && !busy;

  const addInformationAbout = (requirement: RequirementFit): void => {
    setAddOpen(true);
    setContext((current) => (current.trim() ? current : `About “${requirement.text}”: `));
    // The field appears with this render; focus it once it is there.
    requestAnimationFrame(() => {
      const field = contextRef.current;
      if (!field) return;
      field.focus();
      field.setSelectionRange(field.value.length, field.value.length);
    });
  };

  return (
    <Section
      id="fit-heading"
      title="Fit review"
      headingRef={headingRef}
      intro="Each requirement of the posting, next to what your own documents show for it."
    >
      <div className={`${classes.card} ${fit.summary}`} data-testid="fit-summary">
        <div className={fit.score}>
          <p className={fit.scoreValue} data-numeric>
            <span className={fit.scoreNumber}>{view.score}</span>
            <span className={fit.scoreOf}> / 100</span>
          </p>
          <ToneBadge tone={BAND_TONES[view.band]} value={view.band}>
            {BAND_LABELS[view.band]}
          </ToneBadge>
        </div>
        <div className={classes.cardStack}>
          <h3 className={classes.subheading}>Why this score</h3>
          {view.strengths_summary ? <p className={classes.text}>{view.strengths_summary}</p> : null}
          <p className={classes.text} data-numeric data-testid="fit-counts">
            {countsSummary(view)}
            {mustGaps ? <strong> {mustGaps}</strong> : null}
          </p>
          <details className={classes.details}>
            <summary>How is the score calculated?</summary>
            <p className={classes.muted}>
              The score is calculated in code from the statuses below, not by the AI&apos;s opinion:
              a must-have counts three times as much as a nice-to-have; “met” gives full points,
              “partly met” half, “not found” none. A blocking red flag caps the score at 40.
            </p>
          </details>
        </div>
      </div>

      {blocking.length > 0 ? (
        <Notice tone="red" title="Blocking for this job">
          <ul>
            {blocking.map((flag) => (
              <li key={`${flag.kind}:${flag.message}`}>{flag.message}</li>
            ))}
          </ul>
        </Notice>
      ) : null}
      {otherFlags.length > 0 ? (
        <Notice tone="amber" title="Worth checking">
          <ul>
            {otherFlags.map((flag) => (
              <li key={`${flag.kind}:${flag.message}`}>{flag.message}</li>
            ))}
          </ul>
        </Notice>
      ) : null}
      {evidenceIncomplete(view) ? (
        <Notice tone="amber" title="The evidence may be incomplete" testId="evidence-incomplete">
          <p>
            No supporting passage was found for any requirement, so every requirement shows as a
            gap. Check that your CV and project documents are uploaded and readable.
          </p>
          <LinkButton href="/welcome" variant="default" size="xs">
            Check your documents
          </LinkButton>
        </Notice>
      ) : null}
      {warnings.map((warning) => (
        <Notice key={warning} tone="amber">
          <p>{warning}</p>
        </Notice>
      ))}
      {view.extra_context ? (
        <Notice tone="blue" title="Information you added">
          <UntrustedText text={view.extra_context} />
        </Notice>
      ) : null}
      {view.search_rounds > 0 ? (
        <p className={classes.muted}>
          The search of your documents was repeated {view.search_rounds}{" "}
          {view.search_rounds === 1 ? "time" : "times"} with other words to find more evidence.
        </p>
      ) : null}

      <div className={fit.listHeader}>
        <h3 className={classes.subheading}>Requirements and evidence</h3>
        <SegmentedControl
          size="xs"
          aria-label="Which requirements to show"
          value={filter}
          onChange={(value) => setFilter(value === "gaps" ? "gaps" : "all")}
          data={[
            { value: "all", label: `All (${view.requirements.length})` },
            { value: "gaps", label: `Gaps only (${gapCount})` },
          ]}
        />
      </div>

      {groups.length === 0 ? (
        <div className={`${classes.card} ${classes.cardStack}`}>
          <p className={classes.text}>
            {filter === "gaps"
              ? "No gaps: every requirement is met by your documents."
              : "The posting lists no requirements."}
          </p>
          {filter === "gaps" ? (
            <div className={classes.actions}>
              <Button variant="default" size="xs" onClick={() => setFilter("all")}>
                Show all requirements
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {groups.map((group) => (
        <section
          key={group.status}
          className={fit.group}
          aria-label={`${group.heading} (${group.items.length})`}
          data-group={group.status}
        >
          <p className={fit.groupHeading}>
            {group.heading} <span data-numeric>({group.items.length})</span>
          </p>
          <ul className={classes.plainList}>
            {group.items.map((requirement) => (
              <RequirementCard
                key={requirement.id}
                requirement={requirement}
                canAddInformation={canDecide}
                onAddInformation={addInformationAbout}
              />
            ))}
          </ul>
        </section>
      ))}

      {view.questions_to_ask_employer.length > 0 ? (
        <details className={classes.details}>
          <summary>Questions you could ask the employer</summary>
          <ul className={classes.bulletList}>
            {view.questions_to_ask_employer.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </details>
      ) : null}

      {pending ? (
        <section
          className={`${classes.card} ${classes.cardStack}`}
          aria-labelledby="fit-decision-heading"
          data-testid="fit-decision"
        >
          <h3 className={classes.subheading} id="fit-decision-heading">
            Your decision
          </h3>
          {instructions ? <p className={classes.muted}>{instructions}</p> : null}
          <div className={classes.actions}>
            <Button
              onClick={() => onDecide({ action: "continue" })}
              loading={deciding}
              disabled={!canDecide}
              rightSection={<IconArrowRight size={16} aria-hidden="true" />}
            >
              Continue to claim review
            </Button>
            <Button
              variant="default"
              onClick={() => setAddOpen((open) => !open)}
              disabled={!canDecide}
              aria-expanded={addOpen}
              aria-controls="fit-add-information"
            >
              Add information and re-check
            </Button>
            <Button variant="subtle" onClick={() => setConfirmStop(true)} disabled={!canDecide}>
              Stop — not a fit
            </Button>
          </div>
          {addOpen ? (
            <div className={classes.form} id="fit-add-information">
              <Textarea
                ref={contextRef}
                label="What should I know that your documents don't say?"
                description="Only add what is true. The gaps are checked again with it, and it is remembered as something you told me."
                value={context}
                onChange={(event) => setContext(event.currentTarget.value)}
                autosize
                minRows={3}
                maxRows={10}
                error={error?.fields.text}
                disabled={!canDecide}
              />
              <div className={classes.actions}>
                <Button
                  variant="default"
                  onClick={() => onDecide({ action: "add_context", text: context })}
                  loading={deciding}
                  disabled={!canDecide || !context.trim()}
                >
                  Re-check with this information
                </Button>
              </div>
            </div>
          ) : null}
          <RequestError
            error={error}
            title="Couldn't send your decision"
            fieldLabels={{ text: "Your information" }}
            hideFields={addOpen}
          />
        </section>
      ) : reviewAction && DECISION_TAKEN[reviewAction] ? (
        <Notice tone={reviewAction === "stop" ? "neutral" : "green"} testId="fit-decision-taken">
          <p>{DECISION_TAKEN[reviewAction]}</p>
        </Notice>
      ) : null}

      <ConfirmDialog
        opened={confirmStop}
        onClose={() => setConfirmStop(false)}
        onConfirm={() => {
          setConfirmStop(false);
          onDecide({ action: "stop" });
        }}
        title="Stop this application?"
        confirmLabel="Stop — not a fit"
      >
        The application ends here: no claims are reviewed and no drafts are written for this job.
        The job stays on your board.
      </ConfirmDialog>
    </Section>
  );
}
