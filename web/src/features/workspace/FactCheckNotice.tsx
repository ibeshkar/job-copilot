// What: the fact-check state of the newest AI draft, always visible above the editor.
// Why: a draft that could not be fact-checked must never look the same as one that passed.
//      Five states, each with its own words and icon:
//        passed        every statement is backed by an approved claim;
//        issues        statements no approved claim backs — listed with the sentence and reason;
//        needs_review  some statements could not be checked (the judge was unavailable or
//                      capped) — those are listed;
//        unavailable   the check could not run: "Not fact-checked — needs your review";
//        not_run       no check has run for this draft.
//      Below the notice, "Sentence by sentence" lists every checked statement with its
//      verdict, how it was decided and which approved claims back it (when the server sent
//      them; drafts saved before per-statement checks only have the issue list).
//      The check covers what the AI wrote; the user's own later edits are not checked, and the
//      notice says so.
// Used by: DraftPanel.

"use client";

import { IconShieldCheck, IconShieldQuestion, IconShieldX } from "@tabler/icons-react";

import classes from "./DraftPanel.module.css";
import { Notice, ToneBadge, type Tone } from "./parts";
import type { FactCheck } from "./types";

type Statement = NonNullable<FactCheck["statements"]>[number];

export interface FactCheckNoticeProps {
  factCheck: FactCheck | undefined;
  /** The newest revision contains the user's own edits. */
  userEdited: boolean;
}

export const NOT_FACT_CHECKED_TITLE = "Not fact-checked — needs your review";

const EDIT_NOTE =
  "This check covers the text the AI wrote. Your own edits after it are not checked.";

export const NEEDS_REVIEW_TITLE = "Partly fact-checked — needs your review";

export function FactCheckNotice({ factCheck, userEdited }: FactCheckNoticeProps) {
  const statements = factCheck?.statements ?? [];
  return (
    <>
      <FactCheckState factCheck={factCheck} userEdited={userEdited} />
      {statements.length > 0 ? <StatementTable statements={statements} /> : null}
    </>
  );
}

function FactCheckState({ factCheck, userEdited }: FactCheckNoticeProps) {
  const status = factCheck?.status ?? "not_run";
  const issues = factCheck?.issues ?? [];
  const statements = factCheck?.statements ?? [];
  const editNote = userEdited ? <p>{EDIT_NOTE}</p> : null;

  if (status === "needs_review") {
    const unchecked = statements.filter((s) => s.verdict === "not_checked");
    return (
      <div data-testid="fact-check" data-status="needs_review">
        <Notice
          tone="orange"
          title={NEEDS_REVIEW_TITLE}
          icon={<IconShieldQuestion size={18} aria-hidden="true" />}
        >
          <p>
            {factCheck?.message ||
              "Some statements could not be checked automatically, so they are not verified."}
            {factCheck?.judge_reason ? ` ${factCheck.judge_reason}` : ""}
          </p>
          <p>Read these against the claims you approved before you approve this revision.</p>
          {unchecked.length > 0 ? (
            <ul className={classes.issues} aria-label="Statements that were not checked">
              {unchecked.map((statement) => (
                <li key={statement.id}>
                  <blockquote className={classes.issueQuote}>{statement.text}</blockquote>
                </li>
              ))}
            </ul>
          ) : null}
          {issues.length > 0 ? <IssueList issues={issues} /> : null}
          {editNote}
        </Notice>
      </div>
    );
  }

  if (status === "unavailable") {
    return (
      <div data-testid="fact-check" data-status="unavailable">
        <Notice
          tone="orange"
          title={NOT_FACT_CHECKED_TITLE}
          icon={<IconShieldQuestion size={18} aria-hidden="true" />}
        >
          <p>
            {factCheck?.message ||
              "The automatic fact check could not run for this draft, so nothing in it has been verified."}
          </p>
          <p>
            Read every sentence against the claims you approved before you approve this revision.
          </p>
          {issues.length > 0 ? <IssueList issues={issues} /> : null}
          {editNote}
        </Notice>
      </div>
    );
  }

  if (status === "issues") {
    return (
      <div data-testid="fact-check" data-status="issues">
        <Notice
          tone="red"
          title={`Fact check: ${issues.length} ${
            issues.length === 1 ? "statement needs" : "statements need"
          } your attention`}
          icon={<IconShieldX size={18} aria-hidden="true" />}
        >
          <p>
            {factCheck?.message || "These sentences are not backed by a claim you approved."} Edit
            or remove them before you approve.
          </p>
          <IssueList issues={issues} />
          {editNote}
        </Notice>
      </div>
    );
  }

  if (status === "passed") {
    return (
      <div data-testid="fact-check" data-status="passed">
        <Notice
          tone="green"
          title="Fact-checked"
          icon={<IconShieldCheck size={18} aria-hidden="true" />}
        >
          <p>{factCheck?.message || "Every statement is backed by a claim you approved."}</p>
          {editNote}
        </Notice>
      </div>
    );
  }

  return (
    <div data-testid="fact-check" data-status="not_run">
      <Notice
        tone="neutral"
        title="No fact check has run for this draft"
        icon={<IconShieldQuestion size={18} aria-hidden="true" />}
      >
        <p>Read it against the claims you approved before you approve this revision.</p>
      </Notice>
    </div>
  );
}

function IssueList({ issues }: { issues: NonNullable<FactCheck["issues"]> }) {
  return (
    <ul className={classes.issues} aria-label="Statements to review">
      {issues.map((issue) => (
        <li key={`${issue.quote}:${issue.reason}`}>
          <blockquote className={classes.issueQuote}>{issue.quote}</blockquote>
          <span>{issue.reason}</span>
        </li>
      ))}
    </ul>
  );
}

const VERDICTS: Record<Statement["verdict"], { label: string; tone: Tone }> = {
  supported: { label: "Backed", tone: "green" },
  partial: { label: "Partly backed", tone: "amber" },
  unsupported: { label: "Not backed", tone: "red" },
  not_checked: { label: "Not checked", tone: "orange" },
  not_material: { label: "No fact to check", tone: "neutral" },
};

const METHODS: Record<Statement["method"], string> = {
  deterministic: "checked by rules",
  llm: "checked by the AI judge",
  none: "not checked",
};

/** "C2, C5" for claim ids; "basics" is the user's profile, not a claim. */
function sourcesOf(statement: Statement): string {
  const names = (statement.claim_ids ?? []).map((id) => (id === "basics" ? "your profile" : id));
  return names.length > 0 ? `Backed by: ${names.join(", ")}` : "";
}

function StatementTable({ statements }: { statements: Statement[] }) {
  const material = statements.filter((s) => s.verdict !== "not_material");
  return (
    <details className={classes.statements} data-testid="fact-check-statements">
      <summary>
        Sentence by sentence ({material.length} checked{" "}
        {material.length === 1 ? "statement" : "statements"})
      </summary>
      <ol className={classes.issues} aria-label="How each sentence was checked">
        {statements.map((statement) => {
          const verdict = VERDICTS[statement.verdict];
          const sources = sourcesOf(statement);
          return (
            <li key={statement.id} data-verdict={statement.verdict}>
              <ToneBadge tone={verdict.tone} value={statement.verdict}>
                {verdict.label}
              </ToneBadge>{" "}
              <span className={classes.statementMeta}>{METHODS[statement.method]}</span>
              <blockquote className={classes.issueQuote}>{statement.text}</blockquote>
              {statement.reason ? <span>{statement.reason}</span> : null}
              {sources ? <span className={classes.statementMeta}> {sources}</span> : null}
            </li>
          );
        })}
      </ol>
    </details>
  );
}
