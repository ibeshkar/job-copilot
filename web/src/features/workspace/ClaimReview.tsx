// What: the claim review — every statement about the candidate that a draft may use, with the
//       passages that back it, and a decision per claim: approve, edit or reject.
// Why: this is where the user keeps the letter honest. Only approved (or edited) claims go into
//      the letter; a rejected claim will not appear. A claim without evidence starts as
//      "reject": it enters a letter only when the user says it is true. Editing keeps the
//      original wording on screen. The choices survive a refresh (stored in this browser until
//      they are sent).
// Used by: WorkspaceView.

"use client";

import { Button, Radio, Textarea } from "@mantine/core";
import {
  IconCheck,
  IconPencil,
  IconShieldCheck,
  IconShieldQuestion,
  IconX,
} from "@tabler/icons-react";
import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode, type Ref } from "react";

import { EvidenceList } from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { removeStored } from "@/lib/browser-storage";

import claim from "./ClaimReview.module.css";
import {
  CLAIM_DECISION_LABELS,
  claimDecisions,
  formatDateTime,
  initialClaimChoices,
  keptCount,
  type ClaimAction,
  type ClaimChoices,
} from "./model";
import { Notice, RequestError, Section, ToneBadge, type Tone } from "./parts";
import type { ClaimDecision, ClaimView } from "./types";
import classes from "./workspace.module.css";

export interface ClaimReviewProps {
  jobId: number;
  claims: readonly ClaimView[];
  headingRef?: Ref<HTMLHeadingElement>;
  /** The workflow waits for the user's decisions. */
  pending: boolean;
  instructions?: string;
  /** Facts the user confirmed at the review; they are remembered. */
  newFacts?: readonly string[];
  busy: boolean;
  onSubmit: (decisions: ClaimDecision[]) => void;
  submitting: boolean;
  error: ApiError | null;
}

const DECISION_STYLE: Record<ClaimView["user_decision"], { tone: Tone; icon: ReactNode }> = {
  pending: { tone: "neutral", icon: null },
  approved: { tone: "green", icon: <IconCheck size={12} aria-hidden="true" /> },
  edited: { tone: "blue", icon: <IconPencil size={12} aria-hidden="true" /> },
  removed: { tone: "red", icon: <IconX size={12} aria-hidden="true" /> },
};

function SupportBadge({ supported }: { supported: boolean }) {
  return supported ? (
    <ToneBadge
      tone="green"
      value="supported"
      icon={<IconShieldCheck size={12} aria-hidden="true" />}
    >
      Backed by your documents
    </ToneBadge>
  ) : (
    <ToneBadge
      tone="amber"
      value="unsupported"
      icon={<IconShieldQuestion size={12} aria-hidden="true" />}
    >
      No evidence found
    </ToneBadge>
  );
}

function ClaimEvidence({ item }: { item: ClaimView }) {
  const evidence = item.evidence ?? [];
  if (evidence.length === 0) {
    return (
      <p className={classes.muted}>
        Nothing in your documents backs this. Keep it only if it is true — you are vouching for it.
      </p>
    );
  }
  return (
    <EvidenceList
      label={`Evidence for claim ${item.id}`}
      lineClamp={3}
      items={evidence.map((e) => ({
        id: e.chunk_id,
        source: e.doc_name,
        snippet: e.snippet,
        relevance: e.relevance,
      }))}
    />
  );
}

/**
 * Where the unsent choices of one set of claims are kept in this browser. The key changes with
 * the claims themselves (ids and wording), so choices made for an earlier analysis are never
 * applied to different claims that happen to reuse the same ids.
 */
export function claimsDraftKey(userId: number, jobId: number, claims: readonly ClaimView[]) {
  let hash = 5381;
  for (const item of claims) {
    for (const char of `${item.id}\u0000${item.text}\u0000`) {
      hash = ((hash << 5) + hash + (char.codePointAt(0) ?? 0)) | 0;
    }
  }
  return draftKey({
    userId,
    resource: `job:${jobId}:claims`,
    revision: `${claims.length}-${(hash >>> 0).toString(36)}`,
  });
}

function isChoices(value: unknown, claims: readonly ClaimView[]): value is ClaimChoices {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return claims.every((item) => {
    const choice = record[item.id] as { action?: unknown; text?: unknown } | undefined;
    return (
      typeof choice === "object" &&
      choice !== null &&
      (choice.action === "approve" || choice.action === "edit" || choice.action === "reject") &&
      typeof choice.text === "string"
    );
  });
}

interface ClaimFormProps extends Omit<ClaimReviewProps, "headingRef" | "pending" | "newFacts"> {
  userId: number;
}

function ClaimForm({
  jobId,
  claims,
  instructions,
  busy,
  onSubmit,
  submitting,
  error,
  userId,
}: ClaimFormProps) {
  const [choices, setChoices] = useState<ClaimChoices>(() => initialClaimChoices(claims));
  const [restoredAt, setRestoredAt] = useState<Date | null>(null);
  const storageKey = useMemo(() => claimsDraftKey(userId, jobId, claims), [userId, jobId, claims]);
  const autosave = useDraftAutosave<ClaimChoices>(storageKey, choices, {
    onRestore: (stored, savedAt) => {
      if (!isChoices(stored, claims)) return;
      setChoices(stored);
      setRestoredAt(savedAt);
    },
  });

  const set = (id: string, patch: Partial<ClaimChoices[string]>): void =>
    setChoices((current) => {
      const before = current[id];
      if (!before) return current;
      return { ...current, [id]: { ...before, ...patch } };
    });
  const setAll = (pick: (item: ClaimView, current: ClaimAction) => ClaimAction): void =>
    setChoices((current) => {
      const next: ClaimChoices = {};
      for (const item of claims) {
        const before = current[item.id] ?? { action: "reject" as const, text: item.text };
        next[item.id] = { ...before, action: pick(item, before.action) };
      }
      return next;
    });

  const kept = keptCount(claims, choices);
  const emptyEdit = claims.some((item) => {
    const choice = choices[item.id];
    return choice?.action === "edit" && !choice.text.trim();
  });
  const disabled = busy || submitting;
  const hasUnbacked = claims.some((item) => !item.supported);

  return (
    <form
      className={classes.stack}
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(claimDecisions(claims, choices));
      }}
      data-testid="claim-form"
    >
      <Notice tone="blue" title="Only approved claims go into your letter">
        <p>
          The drafts are written only from the claims you approve or edit. A rejected claim will not
          appear anywhere in your letter or your CV bullets.
        </p>
        {instructions ? <p>{instructions}</p> : null}
      </Notice>

      {restoredAt ? (
        <Notice tone="amber" role="status" testId="claims-restored">
          <p>
            Your unsent choices from {formatDateTime(restoredAt)} were restored. They are stored in
            this browser only until you send them.
          </p>
          <Button
            variant="default"
            size="xs"
            type="button"
            onClick={() => {
              setChoices(initialClaimChoices(claims));
              setRestoredAt(null);
              autosave.clear();
            }}
          >
            Start over
          </Button>
        </Notice>
      ) : null}

      <div className={classes.actions}>
        <Button
          variant="subtle"
          size="xs"
          type="button"
          disabled={disabled}
          onClick={() => setAll((item, current) => (item.supported ? "approve" : current))}
        >
          Approve all backed claims
        </Button>
        {hasUnbacked ? (
          <Button
            variant="subtle"
            size="xs"
            type="button"
            disabled={disabled}
            onClick={() => setAll((item, current) => (item.supported ? current : "reject"))}
          >
            Reject all claims without evidence
          </Button>
        ) : null}
      </div>

      <ol className={classes.plainList} aria-label="Claims to review">
        {claims.map((item, index) => {
          const choice = choices[item.id] ?? { action: "reject" as const, text: item.text };
          const fieldError = error?.fields[`decisions.${item.id}`];
          return (
            <li
              key={item.id}
              className={claim.claim}
              data-claim-id={item.id}
              data-action={choice.action}
              data-supported={item.supported ? "true" : "false"}
            >
              <div className={claim.head}>
                <span className={claim.number} data-numeric>
                  Claim {index + 1}
                </span>
                <SupportBadge supported={item.supported} />
              </div>
              <p
                className={claim.text}
                data-struck={choice.action === "reject" ? "true" : undefined}
                data-testid="claim-original"
              >
                {choice.action === "edit" ? (
                  <span className={claim.originalLabel}>Original: </span>
                ) : null}
                {item.text}
              </p>
              <ClaimEvidence item={item} />
              <Radio.Group
                label={`Your decision on claim ${index + 1}`}
                value={choice.action}
                onChange={(value) => set(item.id, { action: value as ClaimAction })}
                classNames={{ label: claim.decisionLabel }}
              >
                <div className={claim.options}>
                  <Radio value="approve" label="Approve" disabled={disabled} />
                  <Radio value="edit" label="Edit" disabled={disabled} />
                  <Radio value="reject" label="Reject" disabled={disabled} />
                </div>
              </Radio.Group>
              {choice.action === "edit" ? (
                <Textarea
                  label={`Your wording for claim ${index + 1}`}
                  description="Say it the way it is true. Your wording replaces the original in the drafts and is remembered as a fact you confirmed."
                  value={choice.text}
                  onChange={(event) => set(item.id, { text: event.currentTarget.value })}
                  autosize
                  minRows={2}
                  maxRows={6}
                  error={
                    fieldError ??
                    (choice.text.trim() ? undefined : "Write the claim, or reject it.")
                  }
                  disabled={disabled}
                />
              ) : fieldError ? (
                <p className={claim.fieldError} role="alert">
                  {fieldError}
                </p>
              ) : null}
              {choice.action === "reject" ? (
                <p className={classes.muted}>Rejected: this will not appear in your drafts.</p>
              ) : null}
            </li>
          );
        })}
      </ol>

      <div className={`${classes.card} ${classes.cardStack}`}>
        <p className={classes.text} role="status" data-testid="claim-counter" data-numeric>
          <strong>
            {kept} of {claims.length}
          </strong>{" "}
          {claims.length === 1 ? "claim" : "claims"} will be used in your drafts.
        </p>
        {kept === 0 ? (
          <p className={claim.fieldError}>
            Keep at least one claim — otherwise there is nothing true to write about.
          </p>
        ) : null}
        <div className={classes.actions}>
          <Button type="submit" loading={submitting} disabled={busy || kept === 0 || emptyEdit}>
            Write my drafts from {kept} {kept === 1 ? "claim" : "claims"}
          </Button>
        </div>
        <RequestError
          error={error}
          title="Couldn't send your decisions"
          fieldLabels={{ decisions: "Claims" }}
          hideFields={Object.keys(error?.fields ?? {}).every((key) => key.startsWith("decisions."))}
        />
      </div>
    </form>
  );
}

function ReviewedClaims({ claims }: { claims: readonly ClaimView[] }) {
  return (
    <ul className={classes.plainList} aria-label="Reviewed claims">
      {claims.map((item) => {
        const style = DECISION_STYLE[item.user_decision];
        return (
          <li
            key={item.id}
            className={claim.claim}
            data-claim-id={item.id}
            data-decision={item.user_decision}
          >
            <div className={claim.head}>
              <ToneBadge tone={style.tone} icon={style.icon} value={item.user_decision}>
                {CLAIM_DECISION_LABELS[item.user_decision]}
              </ToneBadge>
              <SupportBadge supported={item.supported} />
            </div>
            <p className={claim.text} data-struck={item.kept ? undefined : "true"}>
              {item.text}
            </p>
            {item.kept ? (
              <ClaimEvidence item={item} />
            ) : (
              <p className={classes.muted}>Not used in your drafts.</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function ClaimReview({
  claims,
  headingRef,
  pending,
  newFacts = [],
  ...form
}: ClaimReviewProps) {
  const user = useUser();
  const used = claims.filter((item) => item.kept).length;
  const { jobId } = form;
  // Once the decisions are sent, the choices kept in this browser have done their job.
  useEffect(() => {
    if (!pending && claims.length > 0) {
      removeStored("local", claimsDraftKey(user.id, jobId, claims));
    }
  }, [pending, user.id, jobId, claims]);
  return (
    <Section
      id="claims-heading"
      title="Your claims"
      headingRef={headingRef}
      intro={
        pending
          ? "These are the statements about you that the drafts may use. Check each one against its evidence."
          : `Your decisions at the claim review: ${used} of ${claims.length} claims are used in your drafts.`
      }
    >
      {claims.length === 0 ? (
        <Notice tone="amber" title="No claims were found">
          <p>
            Nothing in your documents could be turned into a statement for this job. Add more detail
            to your documents, then check the fit again.
          </p>
        </Notice>
      ) : pending ? (
        <ClaimForm claims={claims} userId={user.id} {...form} />
      ) : (
        <>
          <ReviewedClaims claims={claims} />
          {newFacts.length > 0 ? (
            <Notice tone="blue" title="Remembered as facts you confirmed" testId="new-facts">
              <ul>
                {newFacts.map((fact) => (
                  <li key={fact}>{fact}</li>
                ))}
              </ul>
              <p>
                You can review or remove them under{" "}
                <Link href="/memory">What I know about you</Link>.
              </p>
            </Notice>
          ) : null}
        </>
      )}
    </Section>
  );
}
