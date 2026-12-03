// What: the form to add a role by hand (POST /discovery/listings/manual).
// Why: a role found elsewhere — a company site, a message from a friend — belongs with the
//      discovered roles too, labelled "Manual entry". The link is only stored (the server
//      validates it and never fetches it); the API's messages appear under the fields.
// Used by: SavedListingsView.tsx.

"use client";

import { Button, Group, Modal, Stack, Textarea, TextInput } from "@mantine/core";
import { useForm } from "@mantine/form";

import { ErrorAlert } from "@/components";

import { useAddManualListing } from "./api";
import type { ManualEntryAnswer } from "./types";

interface ManualValues {
  title: string;
  company: string;
  location: string;
  url: string;
  apply_url: string;
  description: string;
}

const FIELDS: readonly (keyof ManualValues)[] = [
  "title",
  "company",
  "location",
  "url",
  "apply_url",
  "description",
];

function looksLikeHttps(value: string): boolean {
  return /^https:\/\/\S+$/i.test(value.trim());
}

export interface ManualEntryFormProps {
  opened: boolean;
  onClose: () => void;
  onAdded: (answer: ManualEntryAnswer) => void;
}

export function ManualEntryForm({ opened, onClose, onAdded }: ManualEntryFormProps) {
  const add = useAddManualListing();
  const form = useForm<ManualValues>({
    mode: "uncontrolled",
    initialValues: {
      title: "",
      company: "",
      location: "",
      url: "",
      apply_url: "",
      description: "",
    },
    validate: {
      title: (value) =>
        value.trim().length >= 2 ? null : "Enter the job title (at least 2 characters).",
      company: (value) =>
        value.trim().length >= 2 ? null : "Enter the company (at least 2 characters).",
      url: (value) =>
        !value.trim() || looksLikeHttps(value)
          ? null
          : "Enter a full https:// link, or leave it empty.",
      apply_url: (value) =>
        !value.trim() || looksLikeHttps(value)
          ? null
          : "Enter a full https:// link, or leave it empty.",
    },
  });

  const close = (): void => {
    if (add.isPending) return;
    add.reset();
    form.reset();
    onClose();
  };

  const submit = (values: ManualValues): void => {
    add.mutate(
      {
        title: values.title.trim(),
        company: values.company.trim(),
        location: values.location.trim() || null,
        url: values.url.trim() || null,
        apply_url: values.apply_url.trim() || null,
        description: values.description.trim() || null,
      },
      {
        onSuccess: (answer) => {
          form.reset();
          add.reset();
          onAdded(answer);
        },
        onError: (error) => {
          const known = Object.fromEntries(
            FIELDS.filter((field) => error.fields[field]).map((field) => [
              field,
              error.fields[field],
            ]),
          );
          form.setErrors(known);
        },
      },
    );
  };

  const unknownFieldErrors =
    add.error !== null &&
    Object.keys(add.error.fields).some((field) => !FIELDS.includes(field as keyof ManualValues));

  return (
    <Modal
      opened={opened}
      onClose={close}
      title="Add a role by hand"
      size="lg"
      closeButtonProps={{ "aria-label": "Close dialog" }}
    >
      <form onSubmit={form.onSubmit(submit)} noValidate aria-label="Add a role by hand">
        <Stack gap="sm">
          <TextInput
            label="Job title"
            required
            autoComplete="off"
            data-autofocus
            key={form.key("title")}
            {...form.getInputProps("title")}
          />
          <TextInput
            label="Company"
            required
            autoComplete="off"
            key={form.key("company")}
            {...form.getInputProps("company")}
          />
          <TextInput
            label="Location"
            autoComplete="off"
            key={form.key("location")}
            {...form.getInputProps("location")}
          />
          <TextInput
            label="Link to the posting"
            description="An https:// link. It is stored for you to open; the app does not load it."
            type="url"
            inputMode="url"
            autoComplete="off"
            key={form.key("url")}
            {...form.getInputProps("url")}
          />
          <TextInput
            label="Application link"
            description="Only if it differs from the posting's link."
            type="url"
            inputMode="url"
            autoComplete="off"
            key={form.key("apply_url")}
            {...form.getInputProps("apply_url")}
          />
          <Textarea
            label="Job text"
            description="Paste the posting's text. It is used when you review your CV or analyse your fit."
            autosize
            minRows={4}
            maxRows={12}
            key={form.key("description")}
            {...form.getInputProps("description")}
          />
          {add.error && (!add.error.hasFieldErrors || unknownFieldErrors) ? (
            <ErrorAlert error={add.error} title="Couldn't add the role" />
          ) : null}
          <Group justify="flex-end" gap="xs">
            <Button variant="default" onClick={close} disabled={add.isPending}>
              Cancel
            </Button>
            <Button type="submit" loading={add.isPending}>
              Add role
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
