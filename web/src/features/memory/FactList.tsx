// What: the facts the user confirmed at a claim check, with edit and delete.
// Used by: MemoryView.tsx.

"use client";

import { Button, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { ConfirmDialog } from "@/components";
import type { ApiError } from "@/lib/api";

import { deleteFact, memoryKeys, updateFact, type Fact } from "./api";
import { EditableItem } from "./EditableItem";
import classes from "./memory.module.css";
import { FACT_LIMITS } from "./memory-model";

function day(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function FactList({ facts }: { facts: Fact[] }) {
  const queryClient = useQueryClient();
  const [toDelete, setToDelete] = useState<Fact | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: memoryKeys.memory });

  const remove = useMutation<void, ApiError, Fact>({
    mutationFn: (fact) => deleteFact(fact.key),
    onSuccess: async () => {
      setToDelete(null);
      await refresh();
    },
  });

  if (facts.length === 0) {
    return (
      <Text size="sm" c="dimmed" data-testid="no-facts">
        No confirmed facts yet. When you approve or correct a statement about you at a job&apos;s
        claim check, it is remembered here and reused for later applications.
      </Text>
    );
  }

  return (
    <>
      <ul className={classes.items} aria-label="Confirmed facts">
        {facts.map((fact) => (
          <EditableItem
            key={fact.key}
            testId="fact"
            text={fact.text}
            inputLabel="Fact"
            noun="fact"
            limits={FACT_LIMITS}
            meta={
              <>
                Confirmed {day(fact.created_at)}
                {fact.job_id !== null && fact.job_id !== undefined ? (
                  <>
                    {" "}
                    · from the claim check of <Link href={`/board/${fact.job_id}`}>this job</Link>
                  </>
                ) : null}
              </>
            }
            onSave={async (text) => {
              await updateFact(fact.key, text);
              await refresh();
            }}
            actions={
              <Button
                variant="subtle"
                color="red"
                size="compact-sm"
                onClick={() => {
                  remove.reset();
                  setToDelete(fact);
                }}
                aria-label={`Delete fact: ${fact.text}`}
              >
                Delete
              </Button>
            }
          />
        ))}
      </ul>
      <ConfirmDialog
        opened={toDelete !== null}
        onClose={() => setToDelete(null)}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
        title="Delete this fact?"
        confirmLabel="Delete fact"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        “{toDelete?.text}” will no longer be used for new drafts. Drafts that already exist keep
        their text.
      </ConfirmDialog>
    </>
  );
}
