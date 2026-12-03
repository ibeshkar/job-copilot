// What: the draft step — the tailored cover letter and CV bullets with their fact-check state,
//       an editor whose unsaved text survives a refresh, saving as a new (immutable) revision,
//       approval bound to one revision, export, "applied with this letter", rewriting a section,
//       the revision list with comparison, ratings and learned style rules.
// Why: this is the text the user sends under their own name. Three rules shape the panel:
//        1. A revision never changes. An edit is kept in this browser until it is saved as a
//           NEW revision — so the approved text can always be named exactly.
//        2. An approval belongs to one revision. After a later edit the panel says which
//           revision is approved and which one needs review, and everything that relies on the
//           approval (final export, "applied with this letter") is offered only for the
//           approved, newest revision. The server checks again; its refusal is shown plainly.
//        3. A draft that was not fact-checked never looks like one that was.
// Used by: WorkspaceView.

"use client";

import { Button, NativeSelect, Textarea } from "@mantine/core";
import {
  IconCircleCheck,
  IconCopy,
  IconDeviceFloppy,
  IconDownload,
  IconEye,
  IconSend,
} from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState, type Ref } from "react";

import { EvidenceList, Prose, RunProgress } from "@/components";
import { draftKey, useDraftAutosave, useRun, useUser } from "@/hooks";
import { api, saveDownload, toApiError, type ApiError, type RunOut, type Schemas } from "@/lib/api";

import { call, useRefreshJob } from "./api";
import { DraftEditor } from "./DraftEditor";
import draftClasses from "./DraftPanel.module.css";
import { DraftRatings } from "./DraftRatings";
import { FactCheckNotice } from "./FactCheckNotice";
import {
  approvalView,
  authorLabel,
  DRAFT_FIELD_OF_ERROR,
  editorValueOf,
  formatDateTime,
  isDirty,
  isEditorValue,
  revisionLabel,
  toDraftsIn,
  type ApprovalView,
  type EditorValue,
} from "./model";
import { Notice, RequestError, Section, ToneBadge, type Tone } from "./parts";
import { RevisionHistory, type ExportFormat } from "./RevisionHistory";
import type {
  ClaimView,
  DraftReviewRequest,
  DraftRevision,
  DraftRevisionSummary,
  Snapshot,
} from "./types";
import { useRunSettled } from "./useWorkflowActions";
import classes from "./workspace.module.css";

export interface DraftPanelProps {
  jobId: number;
  snapshot: Snapshot;
  /** The board column of the job ("saved", "applied", …). */
  jobStatus: string;
  headingRef?: Ref<HTMLHeadingElement>;
  /** A workflow run is working on this job. */
  busy: boolean;
  /** Send a draft-review decision (accept / regenerate) — a run. */
  onDraftReview: (request: DraftReviewRequest) => void;
  reviewing: boolean;
  reviewError: ApiError | null;
}

interface PanelNotice {
  tone: Exclude<Tone, "violet">;
  text: string;
}

const APPROVAL_TONES: Record<ApprovalView["kind"], Exclude<Tone, "violet">> = {
  no_draft: "neutral",
  not_approved: "neutral",
  approved: "green",
  needs_review: "amber",
};

const INSTRUCTION_PRESETS = ["Shorter", "Longer", "More formal", "Warmer and more personal"];

const DRAFT_FIELD_LABELS: Record<string, string> = {
  cv_bullets: "CV bullets",
  body_paragraphs: "Letter text",
  subject: "Subject",
  salutation: "Salutation",
  closing: "Closing",
  recipient_company: "Company",
  base_revision_id: "Revision",
  instruction: "Instructions",
  section: "Section",
};

export function ApprovalBadge({ approval }: { approval: ApprovalView }) {
  return (
    <span data-testid="approval-badge" data-approval={approval.kind}>
      <ToneBadge
        tone={APPROVAL_TONES[approval.kind]}
        value={approval.kind}
        icon={
          approval.kind === "approved" ? (
            <IconCircleCheck size={12} aria-hidden="true" />
          ) : approval.kind === "needs_review" ? (
            <IconEye size={12} aria-hidden="true" />
          ) : undefined
        }
      >
        {approval.badge}
      </ToneBadge>
    </span>
  );
}

function fieldErrors(error: ApiError | null): Partial<Record<keyof EditorValue, string>> {
  const out: Partial<Record<keyof EditorValue, string>> = {};
  for (const [key, message] of Object.entries(error?.fields ?? {})) {
    const field = DRAFT_FIELD_OF_ERROR[key];
    if (field) out[field] = message;
  }
  return out;
}

function BasedOnClaims({ claims }: { claims: readonly ClaimView[] }) {
  const kept = claims.filter((claim) => claim.kept);
  if (kept.length === 0) return null;
  return (
    <details className={classes.details} data-testid="draft-claims">
      <summary>
        The {kept.length} {kept.length === 1 ? "claim" : "claims"} this draft is written from
      </summary>
      <ul className={classes.plainList}>
        {kept.map((claim) => (
          <li key={claim.id} className={`${classes.card} ${classes.cardStack}`}>
            <p className={classes.text}>{claim.text}</p>
            {(claim.evidence ?? []).length > 0 ? (
              <EvidenceList
                label={`Evidence for claim ${claim.id}`}
                lineClamp={3}
                items={(claim.evidence ?? []).map((e) => ({
                  id: e.chunk_id,
                  source: e.doc_name,
                  snippet: e.snippet,
                  relevance: e.relevance,
                }))}
              />
            ) : (
              <p className={classes.muted}>
                {claim.user_decision === "edited"
                  ? "Your own wording — confirmed by you, not by a document."
                  : "Confirmed by you, not by a document."}
              </p>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

interface WorkbenchProps extends Omit<DraftPanelProps, "headingRef"> {
  draft: DraftRevision;
  notice: PanelNotice | null;
  onNotice: (notice: PanelNotice | null) => void;
  onLearnRun: (run: RunOut) => void;
}

function DraftWorkbench({
  jobId,
  snapshot,
  jobStatus,
  draft,
  busy,
  onDraftReview,
  reviewing,
  reviewError,
  notice,
  onNotice,
  onLearnRun,
}: WorkbenchProps) {
  const user = useUser();
  const refresh = useRefreshJob(jobId);
  const canEdit = Boolean(snapshot.can?.edit_drafts);
  const canRegenerate = Boolean(snapshot.can?.draft_review);

  const base = useMemo(() => editorValueOf(draft), [draft]);
  const [value, setValue] = useState<EditorValue>(base);
  const [restoredAt, setRestoredAt] = useState<Date | null>(null);
  const autosave = useDraftAutosave<EditorValue>(
    draftKey({ userId: user.id, resource: `job:${jobId}:drafts`, revision: draft.revision_id }),
    value,
    {
      enabled: canEdit,
      onRestore: (stored, savedAt) => {
        if (!isEditorValue(stored)) return;
        setValue(stored);
        setRestoredAt(savedAt);
      },
    },
  );
  const dirty = isDirty(value, base);
  const approval = approvalView(snapshot, dirty);

  const [section, setSection] = useState<"cover_letter" | "cv_bullets">("cover_letter");
  const [instruction, setInstruction] = useState("");
  const [preview, setPreview] = useState<Schemas["LetterPreview"] | null>(null);

  const path = { job_id: jobId };
  const revisionPath = { job_id: jobId, revision_id: draft.revision_id };

  const save = useMutation<Schemas["DraftSaved"], ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/drafts", {
          params: { path },
          body: { ...toDraftsIn(value), base_revision_id: draft.revision_id },
        }),
      ),
    onSuccess: (saved) => {
      autosave.clear();
      setRestoredAt(null);
      if (!saved.saved) {
        setValue(base);
        onNotice({ tone: "neutral", text: "Nothing changed — no new revision was saved." });
      } else {
        const needsReview = saved.approval.status === "needs_review";
        onNotice({
          tone: needsReview ? "amber" : "green",
          text: needsReview
            ? `Saved as revision ${saved.revision.version}. It needs your review: revision ${saved.approval.approved_version} is still the approved one.`
            : `Saved as revision ${saved.revision.version}.`,
        });
      }
      if (saved.learn_run) onLearnRun(saved.learn_run);
      refresh();
    },
  });

  const approve = useMutation<Schemas["ApprovalInfo"], ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/drafts/{revision_id}/approve", {
          params: { path: revisionPath },
        }),
      ),
    onSuccess: (info) => {
      onNotice({ tone: "green", text: `Revision ${info.approved_version} is approved.` });
      refresh();
    },
    onError: refresh,
  });

  const withdraw = useMutation<Schemas["ApprovalInfo"], ApiError, void>({
    mutationFn: () =>
      call(() => api.DELETE("/api/v1/jobs/{job_id}/approval", { params: { path } })),
    onSuccess: () => {
      onNotice({ tone: "neutral", text: "The approval was withdrawn. No revision is approved." });
      refresh();
    },
  });

  const apply = useMutation<Schemas["TransitionOut"], ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/apply", {
          params: { path },
          body: { revision_id: draft.revision_id },
        }),
      ),
    onSuccess: (moved) => {
      onNotice({
        tone: "green",
        text: moved.applied
          ? `Marked as applied with revision ${draft.version}. The card moved to Applied.`
          : moved.reason || "The job was already marked as applied.",
      });
      refresh();
    },
    // The server refused because the approval no longer fits: show the current state.
    onError: refresh,
  });

  const download = useMutation<
    { fellBack: boolean; version: number },
    ApiError,
    {
      revision: Pick<DraftRevisionSummary, "revision_id" | "version">;
      format: ExportFormat;
      final: boolean;
    }
  >({
    mutationFn: async ({ revision, format, final }) => {
      try {
        const result = await api.GET("/api/v1/jobs/{job_id}/drafts/{revision_id}/export", {
          params: {
            path: { job_id: jobId, revision_id: revision.revision_id },
            query: { format, final },
          },
          parseAs: "blob",
        });
        saveDownload(result, `cover-letter-revision-${revision.version}.${format}`);
        return {
          fellBack: result.response.headers.get("x-export-fallback") === "true",
          version: revision.version,
        };
      } catch (error) {
        throw toApiError(error);
      }
    },
    onSuccess: ({ fellBack, version }) => {
      onNotice(
        fellBack
          ? {
              tone: "amber",
              text: `The file couldn't be built in that format, so revision ${version} was downloaded as plain text instead.`,
            }
          : { tone: "green", text: `Revision ${version} was downloaded.` },
      );
    },
    onError: (error) => {
      if (error.code === "approval_required" || error.code === "stale_revision") refresh();
    },
  });

  const copy = useMutation<void, ApiError, void>({
    mutationFn: async () => {
      const text = await call(() =>
        api.GET("/api/v1/jobs/{job_id}/drafts/{revision_id}/text", {
          params: { path: revisionPath },
        }),
      );
      try {
        await navigator.clipboard.writeText(text.text);
      } catch {
        throw toApiError(new Error("clipboard unavailable"));
      }
    },
    onSuccess: () =>
      onNotice({ tone: "green", text: `Revision ${draft.version} was copied as plain text.` }),
  });

  const layout = useMutation<Schemas["LetterPreview"], ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/drafts/preview", {
          params: { path },
          body: { cover_letter: toDraftsIn(value).cover_letter },
        }),
      ),
    onSuccess: setPreview,
  });

  const discard = (): void => {
    setValue(base);
    setRestoredAt(null);
    autosave.clear();
    save.reset();
    onNotice({ tone: "neutral", text: "Your unsaved edits were discarded." });
  };

  const approveRevision = (): void => {
    onNotice(null);
    if (approval.approveVia === "draft_review") {
      onDraftReview({ action: "accept", revision_id: draft.revision_id });
    } else if (approval.approveVia === "direct") {
      approve.mutate();
    }
  };

  const regenerate = (): void => {
    onNotice(null);
    onDraftReview({
      action: "regenerate",
      revision_id: draft.revision_id,
      section,
      instruction: instruction.trim() || null,
      // Unsaved edits to the other section travel with the request and are kept.
      edited: dirty ? toDraftsIn(value) : null,
    });
  };

  const locked = busy || reviewing;
  const alreadyApplied = jobStatus !== "saved";
  // One filled button at a time: save what is unsaved, then approve, then use the approval.
  const primary: "save" | "approve" | "apply" | "final" | null = dirty
    ? "save"
    : approval.canApprove
      ? "approve"
      : approval.canUseApproval
        ? alreadyApplied
          ? "final"
          : "apply"
        : null;
  const variantFor = (action: typeof primary): "filled" | "default" =>
    primary === action ? "filled" : "default";
  const staleSave = save.error?.code === "stale_revision";

  return (
    <>
      <div className={draftClasses.revisionLine} data-testid="current-revision">
        <strong>{revisionLabel(draft)}</strong>
        <span>{authorLabel(draft)}</span>
        <span>{formatDateTime(draft.created_at)}</span>
        {draft.provenance?.model ? <span>Model: {draft.provenance.model}</span> : null}
        {draft.provenance?.prompt_release ? (
          <span>Prompts: {draft.provenance.prompt_release}</span>
        ) : null}
      </div>

      <div data-testid="approval-state" data-approval={approval.kind}>
        <Notice
          tone={APPROVAL_TONES[approval.kind]}
          title={
            approval.kind === "needs_review"
              ? "This revision needs your review"
              : approval.kind === "approved"
                ? "Approved"
                : "Not approved yet"
          }
        >
          <p>{approval.message}</p>
          {approval.kind === "needs_review" ? (
            <p>
              The final letter and “applied with this letter” are available again once you approve
              revision {approval.currentVersion}.
            </p>
          ) : null}
        </Notice>
      </div>

      <FactCheckNotice factCheck={snapshot.fact_check} userEdited={draft.is_user_edited} />

      {(snapshot.learned_rules ?? []).length > 0 ? (
        <Notice tone="blue" title="Style rules I learned from this job" testId="learned-rules">
          <ul>
            {(snapshot.learned_rules ?? []).map((rule) => (
              <li key={rule.key}>{rule.rule}</li>
            ))}
          </ul>
          <p>
            They shape your future drafts. Review or undo them under{" "}
            <Link href="/memory">What I know about you</Link>.
          </p>
        </Notice>
      ) : null}
      {snapshot.learning_skipped ? (
        <Notice tone="neutral">
          <p>
            Learning from your edits didn&apos;t run this time. Your drafts are saved; nothing else
            is affected.
          </p>
        </Notice>
      ) : null}

      {restoredAt && dirty ? (
        <Notice tone="amber" role="status" title="Unsaved changes restored" testId="draft-restored">
          <p>
            Your edits from {formatDateTime(restoredAt)} were kept in this browser and are back in
            the editor. They are not a revision until you save them.
          </p>
          <Button variant="default" size="xs" onClick={discard}>
            Discard my edits
          </Button>
        </Notice>
      ) : null}

      {canEdit ? (
        <DraftEditor
          value={value}
          onChange={(next) => {
            setValue(next);
            if (notice) onNotice(null);
          }}
          errors={fieldErrors(save.error ?? reviewError)}
          disabled={locked}
        />
      ) : (
        <div className={classes.card}>
          <Prose>
            {[value.subject, value.salutation, ...value.body.split("\n\n"), value.closing]
              .filter(Boolean)
              .map((paragraph, index) => (
                <p key={index} className={draftClasses.readParagraph}>
                  {paragraph}
                </p>
              ))}
          </Prose>
        </div>
      )}

      <div className={`${classes.card} ${classes.cardStack}`} data-testid="draft-actions">
        <p className={classes.muted} role="status" data-testid="draft-status">
          {dirty
            ? `You have unsaved edits on top of revision ${draft.version}. They are kept in this browser until you save them as a new revision.`
            : `The editor shows revision ${draft.version} exactly as saved.`}
        </p>
        <div className={classes.actions}>
          {canEdit ? (
            <Button
              variant={variantFor("save")}
              leftSection={<IconDeviceFloppy size={16} aria-hidden="true" />}
              onClick={() => {
                onNotice(null);
                save.mutate();
              }}
              loading={save.isPending}
              disabled={!dirty || locked}
            >
              Save as new revision
            </Button>
          ) : null}
          {dirty && canEdit ? (
            <Button variant="subtle" onClick={discard} disabled={locked || save.isPending}>
              Discard my edits
            </Button>
          ) : null}
          {approval.approveVia !== null && approval.kind !== "approved" ? (
            <Button
              variant={variantFor("approve")}
              leftSection={<IconCircleCheck size={16} aria-hidden="true" />}
              onClick={approveRevision}
              loading={approve.isPending || (reviewing && approval.approveVia === "draft_review")}
              disabled={!approval.canApprove || locked}
            >
              Approve revision {draft.version}
            </Button>
          ) : null}
          {approval.canUseApproval ? (
            <>
              {alreadyApplied ? null : (
                <Button
                  variant={variantFor("apply")}
                  leftSection={<IconSend size={16} aria-hidden="true" />}
                  onClick={() => {
                    onNotice(null);
                    apply.mutate();
                  }}
                  loading={apply.isPending}
                  disabled={locked}
                >
                  Mark as applied with this letter
                </Button>
              )}
              <Button
                variant={variantFor("final")}
                leftSection={<IconDownload size={16} aria-hidden="true" />}
                onClick={() => download.mutate({ revision: draft, format: "pdf", final: true })}
                disabled={download.isPending}
              >
                Download final PDF
              </Button>
              <Button
                variant="default"
                leftSection={<IconDownload size={16} aria-hidden="true" />}
                onClick={() => download.mutate({ revision: draft, format: "docx", final: true })}
                disabled={download.isPending}
              >
                Download final Word file
              </Button>
            </>
          ) : null}
          {approval.canWithdraw ? (
            <Button
              variant="subtle"
              onClick={() => withdraw.mutate()}
              loading={withdraw.isPending}
              disabled={locked}
            >
              Withdraw approval
            </Button>
          ) : null}
          <Button
            variant="subtle"
            leftSection={<IconCopy size={16} aria-hidden="true" />}
            onClick={() => copy.mutate()}
            loading={copy.isPending}
          >
            Copy revision {draft.version} as text
          </Button>
        </div>
        {dirty && approval.approveVia !== null && approval.kind !== "approved" ? (
          <p className={classes.muted}>
            Save your edits first: an approval is always for a saved revision.
          </p>
        ) : null}
        {!approval.canUseApproval ? (
          <p className={classes.muted} data-testid="final-unavailable">
            {approval.kind === "approved"
              ? "Save or discard your unsaved edits to use the approved revision."
              : `The final letter and “applied with this letter” are offered only for an approved revision. Working copies of every revision are under Revisions below.`}
          </p>
        ) : null}
        {notice ? (
          <Notice tone={notice.tone} role="status" testId="draft-notice">
            <p>{notice.text}</p>
          </Notice>
        ) : null}
        {staleSave ? (
          <Notice tone="amber" role="alert" title="A newer revision exists">
            <p>
              {save.error?.message} Your text is still in the editor — copy what you want to keep,
              then load the newest revision.
            </p>
            <Button variant="default" size="xs" onClick={refresh}>
              Load the newest revision
            </Button>
          </Notice>
        ) : (
          <RequestError
            error={save.error}
            title="Couldn't save the revision"
            fieldLabels={DRAFT_FIELD_LABELS}
          />
        )}
        <RequestError error={approve.error} title="Couldn't approve this revision" />
        <RequestError error={withdraw.error} title="Couldn't withdraw the approval" />
        <RequestError
          error={apply.error}
          title={
            apply.error?.code === "approval_required"
              ? "This needs an approved revision"
              : "Couldn't mark the job as applied"
          }
        />
        <RequestError
          error={download.error}
          title={
            download.error?.code === "approval_required"
              ? "The final letter needs an approved revision"
              : "Couldn't download the file"
          }
        />
        <RequestError error={copy.error} title="Couldn't copy the text" />
        <RequestError
          error={reviewError}
          title="Couldn't send your decision"
          fieldLabels={DRAFT_FIELD_LABELS}
        />
      </div>

      {canEdit ? (
        <details
          className={classes.details}
          onToggle={(event) => {
            if (event.currentTarget.open && preview === null && !layout.isPending) layout.mutate();
          }}
        >
          <summary>Preview the letter as it will be laid out</summary>
          <div className={classes.cardStack}>
            <div className={classes.actions}>
              <Button
                variant="default"
                size="xs"
                onClick={() => layout.mutate()}
                loading={layout.isPending}
              >
                Refresh the preview
              </Button>
            </div>
            <RequestError error={layout.error} title="Couldn't build the preview" />
            {preview ? (
              <div className={draftClasses.preview} data-testid="letter-preview">
                <Prose>
                  {preview.blocks.map((block, index) => (
                    <p
                      key={index}
                      className={draftClasses.previewBlock}
                      data-kind={block.kind}
                      data-bold={(preview.bold ?? []).includes(block.kind) ? "true" : undefined}
                    >
                      {block.text}
                    </p>
                  ))}
                </Prose>
              </div>
            ) : null}
          </div>
        </details>
      ) : null}

      {canRegenerate ? (
        <section
          className={`${classes.card} ${classes.cardStack}`}
          aria-labelledby="rewrite-heading"
          data-testid="regenerate"
        >
          <h3 className={classes.subheading} id="rewrite-heading">
            Ask for a rewrite
          </h3>
          <p className={classes.muted}>
            One section is written again from your approved claims and comes back as a new revision.
            The other section — including your edits to it — is kept.
          </p>
          <div className={classes.form}>
            <NativeSelect
              label="Section to rewrite"
              value={section}
              onChange={(event) =>
                setSection(
                  event.currentTarget.value === "cv_bullets" ? "cv_bullets" : "cover_letter",
                )
              }
              data={[
                { value: "cover_letter", label: "Cover letter" },
                { value: "cv_bullets", label: "CV bullets" },
              ]}
              disabled={locked}
            />
            <Textarea
              label="Instructions (optional)"
              description="Say what should change: tone, length, what to stress."
              value={instruction}
              onChange={(event) => setInstruction(event.currentTarget.value)}
              autosize
              minRows={2}
              maxRows={6}
              error={reviewError?.fields.instruction}
              disabled={locked}
            />
            <div className={classes.actions} role="group" aria-label="Instruction suggestions">
              {INSTRUCTION_PRESETS.map((preset) => (
                <Button
                  key={preset}
                  variant="default"
                  size="compact-xs"
                  onClick={() => setInstruction(preset)}
                  disabled={locked}
                >
                  {preset}
                </Button>
              ))}
            </div>
            <div className={classes.actions}>
              <Button variant="default" onClick={regenerate} loading={reviewing} disabled={locked}>
                Rewrite this section
              </Button>
            </div>
          </div>
        </section>
      ) : null}

      <BasedOnClaims claims={snapshot.claims ?? []} />

      <div className={classes.card}>
        <RevisionHistory
          jobId={jobId}
          revisions={snapshot.revisions ?? []}
          onDownload={(revision, format) => download.mutate({ revision, format, final: false })}
          downloading={download.isPending}
        />
      </div>

      <div className={classes.card}>
        <DraftRatings
          jobId={jobId}
          revisionId={draft.revision_id}
          version={draft.version}
          onLearnRun={onLearnRun}
        />
      </div>
    </>
  );
}

export function DraftPanel({ headingRef, ...props }: DraftPanelProps) {
  const { jobId, snapshot } = props;
  const refresh = useRefreshJob(jobId);
  const [notice, setNotice] = useState<PanelNotice | null>(null);
  // The style-learning run that follows an edit or a rating; when it ends, the snapshot
  // carries the learned rules.
  const [learnRunId, setLearnRunId] = useState<string | null>(null);
  const learn = useRun(learnRunId);
  useRunSettled(learn.run, false, refresh);

  const draft = snapshot.current_draft;
  if (!draft) return null;
  const approval = approvalView(snapshot);

  return (
    <Section
      id="draft-heading"
      title="Your drafts"
      headingRef={headingRef}
      meta={<ApprovalBadge approval={approval} />}
      intro="The cover letter and CV bullets written from the claims you approved. Edit them freely: every save is a new revision."
    >
      {learn.isActive ? (
        <RunProgress run={learn.run} title="Learning from your feedback" headingLevel={3} />
      ) : null}
      <DraftWorkbench
        key={draft.revision_id}
        {...props}
        draft={draft}
        notice={notice}
        onNotice={setNotice}
        onLearnRun={(run) => setLearnRunId(run.id)}
      />
    </Section>
  );
}
