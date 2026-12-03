// What: the style rules this job taught the app, each with Undo, and a notification when an
//       edit or a rating teaches a new one.
// Why: the app changes how it writes future letters from these rules, so the user must learn
//      about a new rule when it happens (not only on the memory page) and be able to take it
//      back right here, next to the draft that taught it. Undo uses the same endpoint as the
//      memory page; afterwards the job and the memory page read what is stored again.
// Used by: DraftPanel.

"use client";

import { Button } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ErrorAlert } from "@/components";
import type { ApiError } from "@/lib/api";

import { memoryKeys, undoLearnedRule } from "../memory/api";
import { invalidateJob, workspaceKeys } from "./api";
import { Notice } from "./parts";
import type { Snapshot } from "./types";
import classes from "./workspace.module.css";

type LearnedRule = NonNullable<Snapshot["learned_rules"]>[number];

export const LEARNED_TITLE = "I learned a new style rule";
export const UNDONE_MESSAGE = "Okay, I forgot that rule. New drafts no longer follow it.";

/**
 * Shows a notification for every rule that appears while the page is open. Rules that were
 * already there when it opened were announced before; they are not announced again.
 */
export function useAnnounceLearnedRules(rules: readonly LearnedRule[]): void {
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (seen.current === null) {
      seen.current = new Set(rules.map((rule) => rule.key));
      return;
    }
    for (const rule of rules) {
      if (seen.current.has(rule.key)) continue;
      seen.current.add(rule.key);
      notifications.show({
        id: `learned-rule-${rule.key}`,
        title: LEARNED_TITLE,
        message: `${rule.rule} You can undo it beside your draft.`,
      });
    }
  }, [rules]);
}

export function LearnedRules({ jobId, rules }: { jobId: number; rules: readonly LearnedRule[] }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("");
  const titleRef = useRef<HTMLParagraphElement>(null);

  const refresh = (): void => {
    void invalidateJob(queryClient, jobId);
    void queryClient.invalidateQueries({ queryKey: memoryKeys.memory });
  };

  const undo = useMutation<void, ApiError, LearnedRule>({
    mutationFn: (rule) => undoLearnedRule(rule.key),
    onSuccess: (_none, rule) => {
      // The list shows the change at once; the reads below confirm it.
      queryClient.setQueryData<Snapshot>(workspaceKeys.workflow(jobId), (snapshot) =>
        snapshot
          ? {
              ...snapshot,
              learned_rules: (snapshot.learned_rules ?? []).filter((r) => r.key !== rule.key),
            }
          : snapshot,
      );
      setStatus(`Undone: “${rule.rule}” is forgotten and no longer applied.`);
      notifications.show({ message: UNDONE_MESSAGE });
      refresh();
      // The button that had focus is gone: keep the keyboard user in this box.
      titleRef.current?.focus();
    },
    // The rule may be gone already (undone on the memory page): show what is stored now.
    onError: refresh,
  });

  if (rules.length === 0 && !status && !undo.error) return null;
  return (
    <div data-testid="learned-rules">
      <Notice tone="blue">
        <p className={classes.noticeTitle} ref={titleRef} tabIndex={-1}>
          Style rules I learned from this job
        </p>
        {rules.length > 0 ? (
          <>
            <p>New letters follow them. Undo any you don&apos;t want.</p>
            <ul className={classes.ruleList} aria-label="Learned style rules">
              {rules.map((rule) => (
                <li key={rule.key} className={classes.ruleItem} data-testid="learned-rule">
                  <span>{rule.rule}</span>
                  <Button
                    variant="default"
                    size="compact-xs"
                    onClick={() => {
                      setStatus("");
                      undo.mutate(rule);
                    }}
                    loading={undo.isPending && undo.variables?.key === rule.key}
                    disabled={undo.isPending && undo.variables?.key !== rule.key}
                    aria-label={`Undo learned rule: ${rule.rule}`}
                  >
                    Undo
                  </Button>
                </li>
              ))}
            </ul>
          </>
        ) : null}
        <p role="status" data-testid="learned-rule-status">
          {status}
        </p>
        <p>
          All your writing rules are under <Link href="/memory">What I know about you</Link>.
        </p>
      </Notice>
      <ErrorAlert error={undo.error} title="The rule was not undone" />
    </div>
  );
}
