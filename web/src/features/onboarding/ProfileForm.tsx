// What: the profile form (who the user is, what they look for, contact details for letters).
// Why: used in the first-run sequence and on "What I know about you". The server validates
//      and normalises (email in lower case, phone in international form) and answers with one
//      message per field, shown under that input. Typed but unsaved text survives a refresh.
// Used by: WelcomeView.tsx, src/features/memory/MemoryView.tsx.

"use client";

import {
  Alert,
  Button,
  Group,
  NativeSelect,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useForm } from "@mantine/form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";

import { ErrorAlert } from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";

import {
  onboardingKeys,
  saveProfile,
  type Profile,
  type ProfileInput,
  type ProfileState,
} from "./api";
import { FieldErrorNote } from "./FieldErrorNote";
import { fingerprint, joinList, parseList } from "./lists";

export interface ProfileFormValues {
  name: string;
  email: string;
  target_roles: string;
  seniority: Profile["seniority"];
  locations: string;
  work_authorisation: string;
  languages: string;
  salary_expectations: string;
  phone: string;
  linkedin: string;
  city: string;
}

const SENIORITIES: { value: Profile["seniority"]; label: string }[] = [
  { value: "intern", label: "Intern" },
  { value: "junior", label: "Junior" },
  { value: "mid", label: "Mid-level" },
  { value: "senior", label: "Senior" },
  { value: "lead", label: "Lead" },
];

export const PROFILE_FIELD_LABELS: Record<keyof ProfileFormValues, string> = {
  name: "Your name",
  email: "Email",
  target_roles: "Target roles",
  seniority: "Seniority",
  locations: "Locations",
  work_authorisation: "Work authorisation",
  languages: "Languages",
  salary_expectations: "Expected salary",
  phone: "Phone",
  linkedin: "LinkedIn",
  city: "City",
};

/** Form values for a saved profile, or for a new one pre-filled with the account's name. */
export function profileToValues(
  profile: Profile | null,
  account: { name?: string; email?: string } = {},
): ProfileFormValues {
  return {
    name: profile?.name ?? account.name ?? "",
    email: profile?.email ?? account.email ?? "",
    target_roles: joinList(profile?.target_roles),
    seniority: profile?.seniority ?? "junior",
    locations: joinList(profile?.locations),
    work_authorisation: profile?.work_authorisation ?? "",
    languages: joinList(profile?.languages),
    salary_expectations: profile?.salary_expectations ?? "",
    phone: profile?.phone ?? "",
    linkedin: profile?.linkedin ?? "",
    city: profile?.city ?? "",
  };
}

export function valuesToProfile(values: ProfileFormValues): ProfileInput {
  return {
    name: values.name.trim(),
    email: values.email.trim(),
    target_roles: parseList(values.target_roles),
    seniority: values.seniority,
    locations: parseList(values.locations),
    work_authorisation: values.work_authorisation.trim(),
    languages: parseList(values.languages),
    salary_expectations: values.salary_expectations.trim() || null,
    phone: values.phone.trim(),
    linkedin: values.linkedin.trim(),
    city: values.city.trim(),
  };
}

export interface ProfileFormProps {
  state: ProfileState;
  submitLabel: string;
  /** Called after a successful save with what the server stored. */
  onSaved?: (state: ProfileState) => void;
  /** Where unsaved text is kept, e.g. "welcome:profile". */
  draftResource: string;
  /** Sample values to offer as "Fill in the sample profile" (nothing is saved by filling). */
  sample?: Profile | null;
  secondaryAction?: ReactNode;
}

export function ProfileForm({
  state,
  submitLabel,
  onSaved,
  draftResource,
  sample = null,
  secondaryAction,
}: ProfileFormProps) {
  const user = useUser();
  const queryClient = useQueryClient();
  const [restored, setRestored] = useState(false);
  const [usedSample, setUsedSample] = useState(false);
  const saved = profileToValues(state.profile, { name: user.display_name, email: user.email });

  const form = useForm<ProfileFormValues>({
    mode: "controlled",
    initialValues: saved,
    // An older saved profile may break today's rules: show what to fix from the start.
    initialErrors: state.problems ?? {},
    validate: {
      name: (value) =>
        value.trim().length < 2 ? "Enter your name (at least 2 characters)." : null,
      email: (value) => (value.trim() ? null : "Enter your email address."),
      target_roles: (value) =>
        parseList(value).length === 0 ? "Enter at least one role you are looking for." : null,
    },
  });

  const draft = useDraftAutosave<ProfileFormValues>(
    draftKey({ userId: user.id, resource: draftResource, revision: fingerprint(state.profile) }),
    form.values,
    {
      onRestore: (stored) => {
        form.setValues({ ...saved, ...stored });
        setRestored(true);
      },
    },
  );

  const save = useMutation<ProfileState, ApiError, ProfileFormValues>({
    mutationFn: (values) => saveProfile(valuesToProfile(values)),
    onSuccess: async (next) => {
      draft.clear();
      setRestored(false);
      setUsedSample(false);
      queryClient.setQueryData(onboardingKeys.profile, next);
      form.setValues(profileToValues(next.profile));
      form.resetDirty();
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

  // Move focus to the first wrong field after the server refused the form.
  const failedFields = save.error?.hasFieldErrors ? save.error.fields : null;
  useEffect(() => {
    if (!failedFields) return;
    const first = Object.keys(PROFILE_FIELD_LABELS).find((field) => field in failedFields);
    if (first) document.getElementById(`profile-${first}`)?.focus();
  }, [failedFields]);

  const discard = (): void => {
    form.setValues(saved);
    form.clearErrors();
    draft.clear();
    setRestored(false);
    setUsedSample(false);
  };

  return (
    <form onSubmit={form.onSubmit((values) => save.mutate(values))} noValidate aria-label="Profile">
      <Stack gap="md">
        {restored ? (
          <Alert color="blue" variant="light" role="status" title="Your unsaved changes are back">
            <Group gap="xs" justify="space-between" wrap="wrap">
              <Text size="sm">
                This form was not saved the last time. The text you typed was kept in this browser.
              </Text>
              <Button variant="default" size="xs" onClick={discard}>
                Discard unsaved changes
              </Button>
            </Group>
          </Alert>
        ) : null}
        {sample ? (
          <Group gap="xs" wrap="wrap">
            <Button
              variant="default"
              size="xs"
              onClick={() => {
                form.setValues(profileToValues(sample));
                form.clearErrors();
                setUsedSample(true);
              }}
            >
              Fill in the sample profile
            </Button>
            <Text size="xs" c="dimmed" role="status">
              {usedSample
                ? "Sample data filled in. Nothing is saved until you press the save button."
                : "Sample data of an invented person, to try the app without typing."}
            </Text>
          </Group>
        ) : null}

        <Text size="xs" c="dimmed">
          Fields marked with * are required.
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <TextInput
            id="profile-name"
            label="Your name"
            autoComplete="name"
            required
            {...form.getInputProps("name")}
          />
          <TextInput
            id="profile-email"
            label="Email"
            description="Printed at the top of your cover letters."
            type="email"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            spellCheck={false}
            required
            {...form.getInputProps("email")}
          />
        </SimpleGrid>
        <TextInput
          id="profile-target_roles"
          label="Target roles"
          description="Separate several with commas, e.g. Junior Data Analyst, BI Developer. Up to 10."
          required
          {...form.getInputProps("target_roles")}
        />
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <NativeSelect
            id="profile-seniority"
            label="Seniority"
            data={SENIORITIES}
            {...form.getInputProps("seniority")}
          />
          <TextInput
            id="profile-locations"
            label="Locations"
            description="Where you want to work, separated by commas, e.g. Berlin, Remote (EU)."
            {...form.getInputProps("locations")}
          />
          <TextInput
            id="profile-work_authorisation"
            label="Work authorisation"
            description="E.g. EU citizen, Blue Card, needs visa sponsorship."
            {...form.getInputProps("work_authorisation")}
          />
          <TextInput
            id="profile-languages"
            label="Languages"
            description="With level, separated by commas, e.g. English C1, German A2."
            {...form.getInputProps("languages")}
          />
          <TextInput
            id="profile-salary_expectations"
            label="Expected salary"
            description="Yearly gross, e.g. 55,000 EUR or 50–60k €. For a monthly amount add “per month”."
            {...form.getInputProps("salary_expectations")}
          />
          <TextInput
            id="profile-city"
            label="City"
            description="Where you live, e.g. Berlin, Germany. Used in the letter head."
            autoComplete="address-level2"
            {...form.getInputProps("city")}
          />
          <TextInput
            id="profile-phone"
            label="Phone"
            description="With country code, e.g. +49 151 12345678."
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            {...form.getInputProps("phone")}
          />
          <TextInput
            id="profile-linkedin"
            label="LinkedIn"
            description="E.g. linkedin.com/in/your-name."
            autoCapitalize="none"
            spellCheck={false}
            {...form.getInputProps("linkedin")}
          />
        </SimpleGrid>

        {save.error?.hasFieldErrors ? (
          <FieldErrorNote count={Object.keys(save.error.fields).length} />
        ) : (
          <ErrorAlert error={save.error} title="The profile was not saved" />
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
