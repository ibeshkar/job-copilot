// What: the writing rules: the ones the app learned from the user's edits and ratings, and
//       the ones the user typed. Add, edit, delete; a learned rule has Undo.
// Why: the app changes how it writes based on these, so the user must see each rule, where it
//      came from, and be able to take a learned one back with one click.
// Used by: MemoryView.tsx.

"use client";

import { Button, Text, TextInput } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ConfirmDialog, ErrorAlert } from "@/components";
import type { ApiError } from "@/lib/api";

import {
  addStyleRule,
  deleteStyleRule,
  memoryKeys,
  undoLearnedRule,
  updateStyleRule,
  type StyleRule,
} from "./api";
import { EditableItem } from "./EditableItem";
import classes from "./memory.module.css";
import {
  isLearnedRule,
  RULE_LIMITS,
  ruleSourceLabel,
  textErrorMessage,
  textProblem,
} from "./memory-model";

export function RuleList({ rules }: { rules: StyleRule[] }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<StyleRule | null>(null);
  const [status, setStatus] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: memoryKeys.memory });

  const add = useMutation<StyleRule, ApiError, string>({
    mutationFn: (text) => addStyleRule(text),
    onSuccess: async () => {
      setDraft("");
      setStatus("Rule added.");
      await refresh();
    },
    onError: (error) => setProblem(textErrorMessage(error)),
  });

  const remove = useMutation<void, ApiError, StyleRule>({
    mutationFn: (rule) => deleteStyleRule(rule.key),
    onSuccess: async () => {
      setToDelete(null);
      setStatus("Rule deleted.");
      await refresh();
    },
  });

  const undo = useMutation<void, ApiError, StyleRule>({
    mutationFn: (rule) => undoLearnedRule(rule.key),
    onSuccess: async (_none, rule) => {
      setStatus(`Undone. “${rule.rule}” is forgotten and no longer applied.`);
      await refresh();
    },
    // The rule may be gone already (undone on the job's page): show what is stored now.
    onError: () => void refresh(),
  });

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (add.isPending) return;
    const local = textProblem(draft, RULE_LIMITS, "rule");
    setProblem(local);
    setStatus("");
    if (!local) add.mutate(draft.trim());
  };

  return (
    <>
      {rules.length === 0 ? (
        <Text size="sm" c="dimmed" data-testid="no-rules">
          No writing rules yet. The app may learn one when you edit a draft and save it; you can
          also add your own below.
        </Text>
      ) : (
        <ul className={classes.items} aria-label="Writing rules">
          {rules.map((rule) => (
            <EditableItem
              key={rule.key}
              testId="style-rule"
              text={rule.rule}
              inputLabel="Writing rule"
              noun="rule"
              limits={RULE_LIMITS}
              meta={
                <>
                  {ruleSourceLabel(rule.source)}
                  {rule.avoid_phrases && rule.avoid_phrases.length > 0
                    ? ` · drafts are checked for: ${rule.avoid_phrases.map((phrase) => `“${phrase}”`).join(", ")}`
                    : ""}
                </>
              }
              onSave={async (text) => {
                setStatus("");
                await updateStyleRule(rule.key, text);
                await refresh();
              }}
              actions={
                isLearnedRule(rule) ? (
                  <Button
                    variant="default"
                    size="compact-sm"
                    loading={undo.isPending && undo.variables?.key === rule.key}
                    onClick={() => {
                      setStatus("");
                      undo.mutate(rule);
                    }}
                    aria-label={`Undo learned rule: ${rule.rule}`}
                  >
                    Undo
                  </Button>
                ) : (
                  <Button
                    variant="subtle"
                    color="red"
                    size="compact-sm"
                    onClick={() => {
                      remove.reset();
                      setStatus("");
                      setToDelete(rule);
                    }}
                    aria-label={`Delete rule: ${rule.rule}`}
                  >
                    Delete
                  </Button>
                )
              }
            />
          ))}
        </ul>
      )}

      <ErrorAlert error={undo.error} title="The rule was not undone" />
      <Text size="sm" role="status" data-testid="rule-status">
        {status}
      </Text>

      <form onSubmit={submit} className={classes.addRow} noValidate aria-label="Add a writing rule">
        <TextInput
          className={classes.addInput}
          label="New writing rule"
          description="In your own words, e.g. Never use the word “passionate”. It applies to every new draft."
          value={draft}
          onChange={(event) => {
            setDraft(event.currentTarget.value);
            setProblem(null);
          }}
          error={problem}
          maxLength={RULE_LIMITS.max * 2}
        />
        <Button type="submit" variant="default" loading={add.isPending}>
          Add rule
        </Button>
      </form>

      <ConfirmDialog
        opened={toDelete !== null}
        onClose={() => setToDelete(null)}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
        title="Delete this writing rule?"
        confirmLabel="Delete rule"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        “{toDelete?.rule}” will no longer be applied to new drafts.
      </ConfirmDialog>
    </>
  );
}
