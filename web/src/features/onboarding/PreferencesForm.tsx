// What: the writing-preferences form: tone, letter length, letter language, deal-breakers.
// Why: used in the first-run sequence and on "What I know about you". Saving is one request;
//      the defaults apply until the user saves something else.
// Used by: WelcomeView.tsx, src/features/memory/MemoryView.tsx.

"use client";

import { Button, Group, Radio, Stack, TextInput } from "@mantine/core";
import { useForm } from "@mantine/form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { ErrorAlert } from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";

import { onboardingKeys, savePreferences, type Preferences, type ProfileState } from "./api";
import { FieldErrorNote } from "./FieldErrorNote";
import { fingerprint, joinList, parseList } from "./lists";

export interface PreferencesFormValues {
  tone: Preferences["tone"];
  letter_length: Preferences["letter_length"];
  letter_language: string;
  deal_breakers: string;
}

export const TONES: { value: Preferences["tone"]; label: string; description: string }[] = [
  {
    value: "formal",
    label: "Formal",
    description: "Polite, no contractions, no exclamation marks.",
  },
  {
    value: "friendly",
    label: "Friendly",
    description: "Warm and natural; contractions are fine. The default.",
  },
  { value: "concise", label: "Concise", description: "Direct, short sentences, no filler." },
];

export const LETTER_LENGTHS: {
  value: Preferences["letter_length"];
  label: string;
  description: string;
}[] = [
  { value: "short", label: "Short", description: "Up to about 180 words." },
  { value: "medium", label: "Medium", description: "Up to about 280 words. The default." },
  { value: "long", label: "Long", description: "Up to about 300 words." },
];

export const DEFAULT_LETTER_LANGUAGE = "Same as the job posting";

export function toneLabel(tone: Preferences["tone"]): string {
  return TONES.find((item) => item.value === tone)?.label ?? tone;
}

export function lengthLabel(length: Preferences["letter_length"]): string {
  return LETTER_LENGTHS.find((item) => item.value === length)?.label ?? length;
}

export function preferencesToValues(preferences: Preferences): PreferencesFormValues {
  return {
    tone: preferences.tone,
    letter_length: preferences.letter_length,
    letter_language: preferences.letter_language,
    deal_breakers: joinList(preferences.deal_breakers),
  };
}

export interface PreferencesFormProps {
  preferences: Preferences;
  submitLabel: string;
  onSaved?: (preferences: Preferences) => void;
  draftResource: string;
  secondaryAction?: ReactNode;
}

export function PreferencesForm({
  preferences,
  submitLabel,
  onSaved,
  draftResource,
  secondaryAction,
}: PreferencesFormProps) {
  const user = useUser();
  const queryClient = useQueryClient();
  const saved = preferencesToValues(preferences);
  const form = useForm<PreferencesFormValues>({ mode: "controlled", initialValues: saved });

  const draft = useDraftAutosave<PreferencesFormValues>(
    draftKey({ userId: user.id, resource: draftResource, revision: fingerprint(preferences) }),
    form.values,
    { onRestore: (stored) => form.setValues({ ...saved, ...stored }) },
  );

  const save = useMutation<Preferences, ApiError, PreferencesFormValues>({
    mutationFn: (values) =>
      savePreferences({
        tone: values.tone,
        letter_length: values.letter_length,
        letter_language: values.letter_language.trim() || DEFAULT_LETTER_LANGUAGE,
        deal_breakers: parseList(values.deal_breakers),
      }),
    onSuccess: async (next) => {
      draft.clear();
      queryClient.setQueryData<ProfileState>(onboardingKeys.profile, (current) =>
        current ? { ...current, preferences: next } : current,
      );
      form.setValues(preferencesToValues(next));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: onboardingKeys.status }),
        queryClient.invalidateQueries({ queryKey: ["insights", "memory"] }),
      ]);
      onSaved?.(next);
    },
    onError: (error) => {
      if (error.hasFieldErrors) form.setErrors({ ...error.fields });
    },
  });

  return (
    <form
      onSubmit={form.onSubmit((values) => save.mutate(values))}
      noValidate
      aria-label="Writing preferences"
    >
      <Stack gap="md">
        <Radio.Group
          label="Tone"
          description="How drafts, chat answers and interview feedback are written for you."
          {...form.getInputProps("tone")}
        >
          <Stack gap="xs" mt="xs">
            {TONES.map((tone) => (
              <Radio
                key={tone.value}
                value={tone.value}
                label={tone.label}
                description={tone.description}
              />
            ))}
          </Stack>
        </Radio.Group>
        <Radio.Group label="Cover letter length" {...form.getInputProps("letter_length")}>
          <Stack gap="xs" mt="xs">
            {LETTER_LENGTHS.map((length) => (
              <Radio
                key={length.value}
                value={length.value}
                label={length.label}
                description={length.description}
              />
            ))}
          </Stack>
        </Radio.Group>
        <TextInput
          label="Language of letters"
          description="E.g. English, Deutsch, or “Same as the job posting”."
          {...form.getInputProps("letter_language")}
        />
        <TextInput
          label="Deal-breakers"
          description="Things you won't accept, separated by commas, e.g. No relocation, Night shifts. The fit analysis takes them into account."
          {...form.getInputProps("deal_breakers")}
        />

        {save.error?.hasFieldErrors ? (
          <FieldErrorNote count={Object.keys(save.error.fields).length} />
        ) : (
          <ErrorAlert error={save.error} title="The preferences were not saved" />
        )}

        <Group justify="flex-end" gap="xs">
          {secondaryAction}
          <Button type="submit" loading={save.isPending}>
            {submitLabel}
          </Button>
        </Group>
      </Stack>
    </form>
  );
}
