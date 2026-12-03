// What: "Delete all my data": says exactly what is removed and asks for the word DELETE.
// Why: it cannot be undone. The button in the dialog stays disabled until the word is typed;
//      the server checks the word again. Afterwards nothing of the old data stays in this
//      browser either (cached answers, unsaved drafts, remembered runs), and the user lands
//      on the first-run page.
// Used by: MemoryView.tsx.

"use client";

import { Button, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmDialog } from "@/components";
import { clearDraftsForUser, useUser } from "@/hooks";
import { RUN_STORAGE_PREFIX } from "@/hooks/useTrackedRun";
import { queryKeys, type ApiError } from "@/lib/api";
import { removeStoredByPrefix } from "@/lib/browser-storage";

import { deleteAllData, type DeleteAllResult } from "./api";
import classes from "./memory.module.css";
import { DELETE_CONFIRM_WORD, DELETED_WITH_ALL_DATA, KEPT_WITH_ALL_DATA } from "./memory-model";

export function DeleteAllData() {
  const user = useUser();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [opened, setOpened] = useState(false);

  const remove = useMutation<DeleteAllResult, ApiError, void>({
    mutationFn: () => deleteAllData(DELETE_CONFIRM_WORD),
    onSuccess: (result) => {
      clearDraftsForUser(user.id);
      removeStoredByPrefix("session", RUN_STORAGE_PREFIX);
      // Forget every cached answer except who is signed in.
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== queryKeys.me[0],
      });
      setOpened(false);
      notifications.show({ title: "All your data was deleted", message: result.message });
      router.push("/welcome");
    },
  });

  return (
    <>
      <Text size="sm">This removes, for your account only:</Text>
      <ul className={classes.deleteList}>
        {DELETED_WITH_ALL_DATA.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <Text size="sm" mb="sm">
        {KEPT_WITH_ALL_DATA} It can&apos;t be undone.
      </Text>
      <Button
        variant="outline"
        color="red"
        onClick={() => {
          remove.reset();
          setOpened(true);
        }}
      >
        Delete all my data
      </Button>
      <ConfirmDialog
        opened={opened}
        onClose={() => setOpened(false)}
        onConfirm={() => remove.mutate()}
        title="Delete all your data?"
        confirmLabel="Delete everything"
        danger
        requireText={DELETE_CONFIRM_WORD}
        loading={remove.isPending}
        error={remove.error}
      >
        Your profile, documents, jobs, drafts, chats, interviews, usage records and the data of
        Gmail tracking, CV reviews and job search are deleted for good. {KEPT_WITH_ALL_DATA}
      </ConfirmDialog>
    </>
  );
}
