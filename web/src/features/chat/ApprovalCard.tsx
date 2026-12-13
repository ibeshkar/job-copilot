// What: the card that asks the user to approve or decline what the copilot wants to do: open
//       a link the user did not type, or change a card on the board.
// Why: this is where the user's decision is made, so the card shows exactly what the server
//      says is waiting and nothing the page made up.
//      - A link is shown as plain text, complete and unshortened, in a monospace box with the
//        site (host) in bold. It is NOT a clickable link: reading it must not open it.
//      - A board change shows which card, and the change (stage from → to, note, next action).
//      - The decision is reported as "approve" or "reject" for the card's approval id. This
//        component never passes a URL, a tool or arguments back: the server looks them up.
//      - Focus is put on the card (not on a button) when it appears, so Enter pressed by
//        reflex approves nothing.
// Used by: Conversation.

"use client";

import { Button, Title, VisuallyHidden } from "@mantine/core";
import { IconAlertTriangle, IconArrowRight } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useId, type ReactNode, type Ref } from "react";

import { CompanyLogo, ErrorAlert, StatusBadge, UntrustedText } from "@/components";
import type { ApiError } from "@/lib/api";

import {
  chatKeys,
  fetchJob,
  type ApprovalDecision,
  type JobDetail,
  type PendingAction,
  type PendingApproval,
} from "./api";
import classes from "./chat.module.css";
import { argEntries, asBoardStage, asJobId, describeUrl, summaryWithoutUrl } from "./format";

export type Decision = ApprovalDecision["decision"];

export interface ApprovalCardProps {
  approval: PendingApproval;
  /** Called with the decision only. The caller sends it with `approval.approval_id`. */
  onDecide: (decision: Decision) => void;
  /** The decision that is being sent, if any (disables both buttons). */
  deciding?: Decision | null;
  /** Why the last decision could not be sent (other than "it changed": see `notice`). */
  error?: ApiError | null;
  /** Shown at the top of the card, e.g. "The request changed while you were deciding". */
  notice?: ReactNode;
  ref?: Ref<HTMLElement>;
}

// ---------------------------------------------------------------- a link

function UrlAction({ action }: { action: PendingAction }) {
  const url = action.url ?? "";
  const shown = describeUrl(url);
  const why = summaryWithoutUrl(action.summary, url);
  return (
    <div className={classes.action} data-kind="url_fetch">
      <p className={classes.fieldLabel} id={`${action.id}-url-label`}>
        The exact address that would be opened
      </p>
      {/* Plain text on purpose: no <a>, nothing to click, nothing fetched by the browser. */}
      <p
        className={classes.urlBox}
        data-testid="approval-url"
        aria-labelledby={`${action.id}-url-label`}
        translate="no"
        dir="ltr"
      >
        {shown.before}
        <strong className={classes.urlHost}>{shown.host}</strong>
        {shown.after}
      </p>
      {shown.host ? (
        <p className={classes.fieldLine}>
          <span className={classes.fieldLabel}>Site</span>{" "}
          <span className={classes.mono} data-testid="approval-host" translate="no" dir="ltr">
            {shown.host}
          </span>
        </p>
      ) : null}
      {shown.cautions.length > 0 ? (
        <ul className={classes.cautions} aria-label="Check before you approve">
          {shown.cautions.map((caution) => (
            <li key={caution}>
              <IconAlertTriangle size={14} aria-hidden="true" /> {caution}
            </li>
          ))}
        </ul>
      ) : null}
      <p className={classes.fieldLine}>
        <span className={classes.fieldLabel}>Why</span>{" "}
        <span>
          {action.label}
          {why ? " — " : ""}
        </span>
        <UntrustedText text={why} as="span" preserveLineBreaks={false} />
      </p>
      <p className={classes.muted}>
        The copilot proposed this address; you did not type it in your last message. Approving
        allows this one address, once, in this chat. Nothing is opened if you decline.
      </p>
    </div>
  );
}

// ---------------------------------------------------------------- a board change

const TRACKER_FIELDS = new Set(["job_id", "status", "note", "next_action"]);

function JobLine({ jobId, job, missing }: { jobId: number; job?: JobDetail; missing: boolean }) {
  if (job) {
    return (
      <>
        <UntrustedText text={job.title} as="span" preserveLineBreaks={false} />
        {job.company ? (
          <>
            {" at "}
            <CompanyLogo
              name={job.company_known ? job.company : null}
              domain={job.company_domain}
              size={24}
              inline
            />
            <UntrustedText text={job.company} as="span" preserveLineBreaks={false} />
          </>
        ) : null}{" "}
        <span className={classes.muted}>(job #{jobId})</span>
      </>
    );
  }
  return (
    <>
      Job #{jobId}
      {missing ? <span className={classes.muted}> — not found on your board</span> : null}
    </>
  );
}

function TrackerAction({ action }: { action: PendingAction }) {
  const args = action.args ?? {};
  const jobId = asJobId(args.job_id);
  const job = useQuery<JobDetail, ApiError>({
    queryKey: chatKeys.job(jobId ?? 0),
    queryFn: ({ signal }) => fetchJob(jobId ?? 0, signal),
    enabled: jobId !== null,
    retry: false,
  });
  const newStage = asBoardStage(args.status);
  const currentStage = asBoardStage(job.data?.status);
  const note = typeof args.note === "string" ? args.note : "";
  const nextAction = typeof args.next_action === "string" ? args.next_action : "";
  const others = argEntries(
    Object.fromEntries(Object.entries(args).filter(([name]) => !TRACKER_FIELDS.has(name))),
  );

  return (
    <div className={classes.action} data-kind="tracker_update">
      <UntrustedText text={action.summary} as="p" className={classes.changeSummary} />
      <dl className={classes.changeList} data-testid="approval-change">
        {jobId !== null ? (
          <div className={classes.changeRow}>
            <dt>Card</dt>
            <dd>
              <JobLine jobId={jobId} job={job.data} missing={job.error?.isNotFound ?? false} />
            </dd>
          </div>
        ) : null}
        {typeof args.status === "string" && args.status ? (
          <div className={classes.changeRow}>
            <dt>Stage</dt>
            <dd className={classes.stageChange}>
              {currentStage ? (
                <>
                  <VisuallyHidden component="span">from </VisuallyHidden>
                  <StatusBadge kind="stage" value={currentStage} />
                  <IconArrowRight size={14} aria-hidden="true" />
                  <VisuallyHidden component="span">to </VisuallyHidden>
                </>
              ) : (
                <span>move to </span>
              )}
              {newStage ? (
                <StatusBadge kind="stage" value={newStage} />
              ) : (
                <UntrustedText text={args.status} as="span" preserveLineBreaks={false} />
              )}
            </dd>
          </div>
        ) : null}
        {note ? (
          <div className={classes.changeRow}>
            <dt>Note to add</dt>
            <dd>
              <UntrustedText text={note} as="span" />
            </dd>
          </div>
        ) : null}
        {nextAction ? (
          <div className={classes.changeRow}>
            <dt>Next action</dt>
            <dd>
              <UntrustedText text={nextAction} as="span" />
            </dd>
          </div>
        ) : null}
        {others.map((entry) => (
          <div key={entry.name} className={classes.changeRow}>
            <dt>{entry.name}</dt>
            <dd>
              <UntrustedText text={entry.value} as="span" />
            </dd>
          </div>
        ))}
      </dl>
      <p className={classes.muted}>Nothing on the board changes if you decline.</p>
    </div>
  );
}

// ---------------------------------------------------------------- the card

function wording(actions: PendingAction[]): { heading: string; approve: string; decline: string } {
  const only = actions.length === 1 ? actions[0] : undefined;
  if (only?.kind === "url_fetch") {
    return {
      heading: "The copilot wants to open this link",
      approve: "Approve and open this link",
      decline: "Decline",
    };
  }
  if (only?.kind === "tracker_update") {
    return {
      heading: "The copilot wants to change your board",
      approve: "Approve this change",
      decline: "Decline",
    };
  }
  return {
    heading: `The copilot wants to do ${actions.length} things`,
    approve: `Approve all ${actions.length}`,
    decline: "Decline all",
  };
}

export function ApprovalCard({
  approval,
  onDecide,
  deciding = null,
  error = null,
  notice,
  ref,
}: ApprovalCardProps) {
  const headingId = useId();
  const { actions } = approval;
  const words = wording(actions);
  const busy = deciding !== null;

  return (
    <section
      ref={ref}
      className={classes.approval}
      aria-labelledby={headingId}
      tabIndex={-1}
      data-testid="approval-card"
      data-approval-id={approval.approval_id}
      data-kind={actions.length === 1 ? actions[0]?.kind : "several"}
    >
      {notice}
      <div className={classes.approvalHeader}>
        <Title order={2} size="h4" id={headingId} className={classes.approvalTitle}>
          {words.heading}
        </Title>
        <StatusBadge kind="workflow" value="needs_review" label="Needs your decision" />
      </div>
      {actions.length > 1 ? (
        <p className={classes.muted}>Your decision covers everything listed here.</p>
      ) : null}
      <ol className={classes.actionList} data-single={actions.length === 1 ? "true" : undefined}>
        {actions.map((action) => (
          <li key={action.id}>
            {action.kind === "url_fetch" ? (
              <UrlAction action={action} />
            ) : (
              <TrackerAction action={action} />
            )}
          </li>
        ))}
      </ol>
      <ErrorAlert error={error} title="Your decision wasn't sent" />
      <div className={classes.approvalButtons}>
        <Button
          onClick={() => onDecide("approve")}
          loading={deciding === "approve"}
          disabled={busy && deciding !== "approve"}
        >
          {words.approve}
        </Button>
        <Button
          variant="default"
          onClick={() => onDecide("reject")}
          loading={deciding === "reject"}
          disabled={busy && deciding !== "reject"}
        >
          {words.decline}
        </Button>
      </div>
    </section>
  );
}
