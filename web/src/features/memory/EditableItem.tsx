// What: one remembered text (a fact or a writing rule) with Edit in place.
// Why: facts and rules are edited the same way: the text becomes a labelled input, Save sends
//      it, the server's message appears under the input, Cancel puts the saved text back.
// Used by: FactList.tsx, RuleList.tsx.

"use client";

import { Button, Group, Textarea } from "@mantine/core";
import { useState, type FormEvent, type ReactNode } from "react";

import type { ApiError } from "@/lib/api";

import classes from "./memory.module.css";
import { textErrorMessage, textProblem } from "./memory-model";

export interface EditableItemProps {
  text: string;
  /** Line under the text: where it came from, when. */
  meta?: ReactNode;
  /** Accessible name of the input while editing, e.g. "Writing rule". */
  inputLabel: string;
  /** Used in validation messages, e.g. "rule". */
  noun: string;
  limits: { min: number; max: number };
  /** Saves the new text; rejects with an ApiError. */
  onSave: (text: string) => Promise<unknown>;
  /** Buttons beside Edit (Delete, Undo). */
  actions?: ReactNode;
  testId?: string;
}

export function EditableItem({
  text,
  meta,
  inputLabel,
  noun,
  limits,
  onSave,
  actions,
  testId,
}: EditableItemProps) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(text);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    if (saving) return;
    const local = textProblem(value, limits, noun);
    setProblem(local);
    if (local) return;
    setSaving(true);
    try {
      await onSave(value.trim());
      setEditing(false);
    } catch (error) {
      setProblem(textErrorMessage(error as ApiError));
    } finally {
      setSaving(false);
    }
  };

  if (editing) {
    return (
      <li className={classes.item} data-testid={testId}>
        <form onSubmit={(event) => void submit(event)} className={classes.itemBody} noValidate>
          <Textarea
            label={inputLabel}
            value={value}
            onChange={(event) => {
              setValue(event.currentTarget.value);
              setProblem(null);
            }}
            error={problem}
            autosize
            minRows={2}
            maxLength={limits.max * 2}
            autoFocus
          />
          <Group gap="xs" mt="xs">
            <Button type="submit" size="compact-sm" loading={saving}>
              Save
            </Button>
            <Button
              variant="default"
              size="compact-sm"
              disabled={saving}
              onClick={() => {
                setEditing(false);
                setValue(text);
                setProblem(null);
              }}
            >
              Cancel
            </Button>
          </Group>
        </form>
      </li>
    );
  }

  return (
    <li className={classes.item} data-testid={testId}>
      <div className={classes.itemBody}>
        <p className={classes.itemText}>{text}</p>
        {meta ? <p className={classes.itemMeta}>{meta}</p> : null}
      </div>
      <div className={classes.itemActions}>
        <Button
          variant="subtle"
          size="compact-sm"
          onClick={() => {
            setValue(text);
            setProblem(null);
            setEditing(true);
          }}
          aria-label={`Edit ${noun}: ${text}`}
        >
          Edit
        </Button>
        {actions}
      </div>
    </li>
  );
}
