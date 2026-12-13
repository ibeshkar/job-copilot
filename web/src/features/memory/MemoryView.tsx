// What: "What I know about you": the profile, writing preferences, documents, confirmed
//       facts and writing rules the app keeps for the signed-in user, what the AI actions
//       cost, and "Delete all my data".
// Why: the user stays in control of what is remembered. Everything is shown as it is stored;
//      each item can be changed or removed here, and learned writing rules can be undone.
// Used by: src/app/(app)/memory/page.tsx.

"use client";

import { Button, Skeleton, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { ConfirmDialog, EmptyState, ErrorAlert, LinkButton, PageHeader } from "@/components";
import type { ApiError } from "@/lib/api";

import {
  deleteProfile,
  fetchOnboarding,
  fetchProfileState,
  onboardingKeys,
  resetPreferences,
  type OnboardingStatus,
  type Preferences,
  type Profile,
  type ProfileState,
} from "../onboarding/api";
import { DocumentsPanel } from "../onboarding/DocumentsPanel";
import { fingerprint, joinList } from "../onboarding/lists";
import { lengthLabel, PreferencesForm, toneLabel } from "../onboarding/PreferencesForm";
import { PROFILE_FIELD_LABELS, ProfileForm } from "../onboarding/ProfileForm";
import { welcomeHref } from "../onboarding/steps";

import { fetchMemory, memoryKeys, type Memory } from "./api";
import { DeleteAllData } from "./DeleteAllData";
import { FactList } from "./FactList";
import classes from "./memory.module.css";
import { RuleList } from "./RuleList";
import { UsagePanel } from "./UsagePanel";

const SECTIONS = [
  { id: "profile", label: "Profile" },
  { id: "preferences", label: "Writing preferences" },
  { id: "documents", label: "Documents" },
  { id: "facts", label: "Confirmed facts" },
  { id: "rules", label: "Writing rules" },
  { id: "usage", label: "Usage and cost" },
  { id: "delete", label: "Delete all my data" },
] as const;

type SectionId = (typeof SECTIONS)[number]["id"];

function Section({
  id,
  lead,
  actions,
  danger = false,
  children,
}: {
  id: SectionId;
  lead: string;
  actions?: ReactNode;
  danger?: boolean;
  children: ReactNode;
}) {
  const label = SECTIONS.find((section) => section.id === id)?.label ?? id;
  return (
    <section
      id={id}
      className={classes.section}
      aria-labelledby={`${id}-title`}
      data-danger={danger}
      data-testid={`memory-${id}`}
    >
      <div className={classes.sectionHeader}>
        <div>
          <Title order={2} size="h3" id={`${id}-title`} className={classes.sectionTitle}>
            {label}
          </Title>
          <p className={classes.sectionLead}>{lead}</p>
        </div>
        {actions ? <div className={classes.actions}>{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

const NOT_SET = "Not set";
const PROFILE_LABELS: Record<string, string> = PROFILE_FIELD_LABELS;

function seniorityLabel(value: Profile["seniority"]): string {
  return value === "mid" ? "Mid-level" : value.charAt(0).toUpperCase() + value.slice(1);
}

function profileFacts(profile: Profile): [string, string][] {
  return [
    ["Name", profile.name],
    ["Email", profile.email],
    ["Target roles", joinList(profile.target_roles)],
    ["Seniority", seniorityLabel(profile.seniority)],
    ["Locations", joinList(profile.locations)],
    ["Work authorisation", profile.work_authorisation],
    ["Languages", joinList(profile.languages)],
    ["Expected salary", profile.salary_expectations ?? ""],
    ["City", profile.city],
    ["Phone", profile.phone],
    ["LinkedIn", profile.linkedin],
  ];
}

function preferenceFacts(preferences: Preferences): [string, string][] {
  return [
    ["Tone", toneLabel(preferences.tone)],
    ["Cover letter length", lengthLabel(preferences.letter_length)],
    ["Language of letters", preferences.letter_language],
    ["Deal-breakers", joinList(preferences.deal_breakers)],
  ];
}

function Facts({ rows, label }: { rows: [string, string][]; label: string }) {
  return (
    <dl className={classes.facts} aria-label={label}>
      {rows.map(([name, value]) => (
        <div key={name} style={{ display: "contents" }}>
          <dt>{name}</dt>
          <dd>
            {value.trim() ? (
              value
            ) : (
              <Text span c="dimmed" inherit>
                {NOT_SET}
              </Text>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function MemoryView() {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<"profile" | "preferences" | null>(null);
  const [confirm, setConfirm] = useState<"profile" | "preferences" | null>(null);

  const memory = useQuery<Memory, ApiError>({
    queryKey: memoryKeys.memory,
    queryFn: ({ signal }) => fetchMemory(signal),
  });
  // The forms need the profile with the server's notes on what an older profile must fix.
  const profileState = useQuery<ProfileState, ApiError>({
    queryKey: onboardingKeys.profile,
    queryFn: ({ signal }) => fetchProfileState(signal),
  });
  const setup = useQuery<OnboardingStatus, ApiError>({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });

  const refresh = async (): Promise<void> => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: memoryKeys.memory }),
      queryClient.invalidateQueries({ queryKey: onboardingKeys.profile }),
      queryClient.invalidateQueries({ queryKey: onboardingKeys.status }),
    ]);
  };

  const removeProfile = useMutation<void, ApiError, void>({
    mutationFn: () => deleteProfile(),
    onSuccess: async () => {
      setConfirm(null);
      setEditing(null);
      await refresh();
      notifications.show({ message: "Profile deleted." });
    },
  });
  const reset = useMutation<Preferences, ApiError, void>({
    mutationFn: () => resetPreferences(),
    onSuccess: async () => {
      setConfirm(null);
      setEditing(null);
      await refresh();
      notifications.show({ message: "Writing preferences are back to the defaults." });
    },
  });

  const header = (
    <PageHeader
      title="Memory"
      description="What I know about you: everything Job-Copilot keeps about you, as it is stored. Change or remove any of it here."
    />
  );

  if (memory.error) {
    return (
      <>
        {header}
        <ErrorAlert
          error={memory.error}
          title="Couldn't load what is stored about you"
          onRetry={() => void memory.refetch()}
          retrying={memory.isFetching}
        />
      </>
    );
  }
  if (!memory.data) {
    return (
      <>
        {header}
        <Stack gap="md" maw="52rem" role="status" aria-label="Loading what is stored about you">
          <Skeleton height={180} />
          <Skeleton height={120} />
          <Skeleton height={120} />
        </Stack>
      </>
    );
  }

  const data = memory.data;
  const problems = Object.entries(profileState.data?.problems ?? {});

  return (
    <>
      {header}
      <nav aria-label="On this page">
        <ul className={classes.toc}>
          {SECTIONS.map((section) => (
            <li key={section.id}>
              <a href={`#${section.id}`}>{section.label}</a>
            </li>
          ))}
        </ul>
      </nav>

      {data.is_empty ? (
        <div style={{ marginBottom: "var(--mantine-spacing-lg)" }}>
          <EmptyState
            title="Nothing is stored about you yet"
            description="Add your profile and your CV to start. Whatever you add shows up on this page, where you can change or delete it at any time."
            action={<LinkButton href={welcomeHref()}>Get started</LinkButton>}
          />
        </div>
      ) : null}

      <Section
        id="profile"
        lead="Who you are and what you are looking for. Used to judge postings and at the top of your letters."
        actions={
          data.profile && editing !== "profile" ? (
            <>
              <Button variant="default" size="compact-sm" onClick={() => setEditing("profile")}>
                Edit profile
              </Button>
              <Button
                variant="subtle"
                color="red"
                size="compact-sm"
                onClick={() => {
                  removeProfile.reset();
                  setConfirm("profile");
                }}
              >
                Delete profile
              </Button>
            </>
          ) : null
        }
      >
        {editing === "profile" && profileState.data ? (
          <ProfileForm
            key={fingerprint(profileState.data.profile)}
            state={profileState.data}
            submitLabel="Save profile"
            draftResource="memory:profile"
            onSaved={() => {
              setEditing(null);
              notifications.show({ message: "Profile saved." });
            }}
            secondaryAction={
              <Button variant="default" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            }
          />
        ) : data.profile ? (
          <>
            {problems.length > 0 ? (
              <Text size="sm" role="status" mb="sm">
                {problems.length === 1 ? "One field needs" : `${problems.length} fields need`} an
                update to meet today&apos;s rules:{" "}
                {problems.map(([field]) => PROFILE_LABELS[field] ?? field).join(", ")}. Choose “Edit
                profile”.
              </Text>
            ) : null}
            <Facts rows={profileFacts(data.profile)} label="Profile" />
          </>
        ) : (
          <Stack gap="xs" align="flex-start">
            <Text size="sm" c="dimmed" data-testid="no-profile">
              No profile is saved. Without one, jobs can&apos;t be analysed.
            </Text>
            <LinkButton href={welcomeHref("profile")} variant="default">
              Add your profile
            </LinkButton>
          </Stack>
        )}
      </Section>

      <Section
        id="preferences"
        lead="How drafts are written for you."
        actions={
          editing !== "preferences" ? (
            <>
              <Button variant="default" size="compact-sm" onClick={() => setEditing("preferences")}>
                Edit preferences
              </Button>
              {setup.data?.has_preferences ? (
                <Button
                  variant="subtle"
                  size="compact-sm"
                  onClick={() => {
                    reset.reset();
                    setConfirm("preferences");
                  }}
                >
                  Reset to defaults
                </Button>
              ) : null}
            </>
          ) : null
        }
      >
        {editing === "preferences" ? (
          <PreferencesForm
            key={fingerprint(data.preferences)}
            preferences={data.preferences}
            submitLabel="Save preferences"
            draftResource="memory:preferences"
            onSaved={() => {
              setEditing(null);
              notifications.show({ message: "Writing preferences saved." });
            }}
            secondaryAction={
              <Button variant="default" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            }
          />
        ) : (
          <>
            <Facts rows={preferenceFacts(data.preferences)} label="Writing preferences" />
            {setup.data && !setup.data.has_preferences ? (
              <Text size="xs" c="dimmed" mt="xs">
                These are the defaults; you have not changed them.
              </Text>
            ) : null}
          </>
        )}
      </Section>

      <Section
        id="documents"
        lead="Your CV and other files. Fit analyses and drafts may only state what a passage from these files supports."
      >
        <DocumentsPanel sampleAvailable={false} headingLevel={3} />
      </Section>

      <Section
        id="facts"
        lead="Statements about you that you confirmed at a claim check. They are reused in later applications."
      >
        <FactList facts={data.facts} />
      </Section>

      <Section
        id="rules"
        lead="How the app writes for you. Some rules are learned from your edits and ratings; those can be undone."
      >
        <RuleList rules={data.style_rules} />
      </Section>

      <Section id="usage" lead="Tokens and estimated cost of your own AI actions on this server.">
        <UsagePanel />
      </Section>

      <Section id="delete" lead="Start over, or leave nothing behind." danger>
        <DeleteAllData />
      </Section>

      <ConfirmDialog
        opened={confirm === "profile"}
        onClose={() => setConfirm(null)}
        onConfirm={() => removeProfile.mutate()}
        title="Delete your profile?"
        confirmLabel="Delete profile"
        danger
        loading={removeProfile.isPending}
        error={removeProfile.error}
      >
        Your name, target roles and contact details are removed. Documents, jobs and drafts stay,
        but no job can be analysed until you add a profile again.
      </ConfirmDialog>
      <ConfirmDialog
        opened={confirm === "preferences"}
        onClose={() => setConfirm(null)}
        onConfirm={() => reset.mutate()}
        title="Reset writing preferences?"
        confirmLabel="Reset preferences"
        loading={reset.isPending}
        error={reset.error}
      >
        Tone, letter length, language and deal-breakers go back to the defaults: friendly, medium,
        the posting&apos;s language, no deal-breakers.
      </ConfirmDialog>
    </>
  );
}
