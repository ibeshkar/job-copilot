// What: "What I know about you": the profile and confirmed facts, writing preferences,
//       writing rules (learned and your own), documents, what the AI actions cost, and
//       "Delete all my data". Each group says where its data came from and how it is used.
// Why: the user stays in control of what is remembered. Everything is shown as it is stored;
//      each item can be changed or removed here, and learned writing rules can be undone.
//      Copilot Chat's "Add documents" leads to #documents.
// Used by: src/app/(app)/memory/page.tsx.

"use client";

import { Button, Skeleton, Stack, Text, Title } from "@mantine/core";
import {
  IconAdjustments,
  IconChartBar,
  IconFiles,
  IconPencilCheck,
  IconTrash,
  IconUpload,
  IconUserCircle,
  type TablerIcon,
} from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { ConfirmDialog, EmptyState, ErrorAlert, Icon, LinkButton, PageHeader } from "@/components";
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

/** The groups of the page, in order; "facts" belongs to the profile group. */
const SECTIONS = [
  { id: "profile", label: "Profile", icon: IconUserCircle, group: true },
  { id: "facts", label: "Confirmed facts", icon: IconUserCircle, group: false },
  { id: "preferences", label: "Preferences", icon: IconAdjustments, group: true },
  { id: "rules", label: "Learned writing rules", icon: IconPencilCheck, group: true },
  { id: "documents", label: "Documents", icon: IconFiles, group: true },
  { id: "usage", label: "Usage", icon: IconChartBar, group: true },
  { id: "delete", label: "Delete all my data", icon: IconTrash, group: true },
] as const satisfies readonly { id: string; label: string; icon: TablerIcon; group: boolean }[];

type SectionId = (typeof SECTIONS)[number]["id"];

function Section({
  id,
  lead,
  source,
  use,
  actions,
  danger = false,
  nested = false,
  children,
}: {
  id: SectionId;
  lead: string;
  /** Where the data came from. */
  source?: string;
  /** How it affects answers. */
  use?: string;
  actions?: ReactNode;
  danger?: boolean;
  /** A part of the group above (no card of its own). */
  nested?: boolean;
  children: ReactNode;
}) {
  const section = SECTIONS.find((candidate) => candidate.id === id)!;
  return (
    <section
      id={id}
      className={classes.section}
      aria-labelledby={`${id}-title`}
      data-danger={danger}
      data-nested={nested || undefined}
      data-testid={`memory-${id}`}
    >
      <div className={classes.sectionHeader}>
        {!nested ? (
          <span className={classes.sectionIcon} aria-hidden="true">
            <Icon icon={section.icon} size={22} />
          </span>
        ) : null}
        <div className={classes.sectionHeading}>
          <Title
            order={nested ? 3 : 2}
            size={nested ? "h4" : "h3"}
            id={`${id}-title`}
            className={classes.sectionTitle}
          >
            {section.label}
          </Title>
          <p className={classes.sectionLead}>{lead}</p>
        </div>
        {actions ? <div className={classes.actions}>{actions}</div> : null}
      </div>
      {source || use ? (
        <dl className={classes.provenance}>
          {source ? (
            <div>
              <dt>Comes from</dt>
              <dd>{source}</dd>
            </div>
          ) : null}
          {use ? (
            <div>
              <dt>Used for</dt>
              <dd>{use}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}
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
        <div key={name} className={classes.factRow}>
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
      action={
        <LinkButton href="#documents" leftSection={<Icon icon={IconUpload} size={16} />}>
          Add documents
        </LinkButton>
      }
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
      <div className={classes.layout}>
        <nav aria-label="On this page" className={classes.tocNav}>
          <ul className={classes.toc}>
            {SECTIONS.filter((section) => section.group).map((section) => (
              <li key={section.id}>
                <a href={`#${section.id}`} data-danger={section.id === "delete" || undefined}>
                  <Icon icon={section.icon} size={20} />
                  {section.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className={classes.content}>
          {data.is_empty ? (
            <div>
              <EmptyState
                title="Nothing is stored about you yet"
                description="Add your profile and your CV to start. Whatever you add shows up on this page, where you can change or delete it at any time."
                action={<LinkButton href={welcomeHref()}>Get started</LinkButton>}
              />
            </div>
          ) : null}

          <div className={classes.group} data-testid="memory-group-profile">
            <Section
              id="profile"
              lead="Who you are and what you are looking for."
              source="What you typed at setup or here."
              use="Judging postings against your target roles, seniority, places and languages; the top of your letters."
              actions={
                data.profile && editing !== "profile" ? (
                  <>
                    <Button
                      variant="default"
                      size="compact-sm"
                      onClick={() => setEditing("profile")}
                    >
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
                      {problems.length === 1 ? "One field needs" : `${problems.length} fields need`}{" "}
                      an update to meet today&apos;s rules:{" "}
                      {problems.map(([field]) => PROFILE_LABELS[field] ?? field).join(", ")}. Choose
                      “Edit profile”.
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
              id="facts"
              nested
              lead="Statements about you that you confirmed at a claim check."
              source="Claims you approved on a job's claim check."
              use="Reused in later drafts; a draft may state nothing about you beyond these and your documents."
            >
              <FactList facts={data.facts} />
            </Section>
          </div>

          <Section
            id="preferences"
            lead="How drafts are written for you."
            source="Your choices at setup or here; defaults until you change them."
            use="The tone, length and language of letters, chat answers, interview feedback and the help bot; deal-breakers flag postings."
            actions={
              editing !== "preferences" ? (
                <>
                  <Button
                    variant="default"
                    size="compact-sm"
                    onClick={() => setEditing("preferences")}
                  >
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
            id="rules"
            lead="How the app writes for you. Learned rules can be undone; your own can be edited or deleted."
            source="Learned from your edits to drafts and from your ratings, or added by you."
            use="Every new draft follows them; a plain-code check removes words a rule bans."
          >
            <RuleList rules={data.style_rules} />
          </Section>

          <Section
            id="documents"
            lead="Your CV and other files: the knowledge base about your work."
            source="Files you uploaded, or the sample documents in a demo."
            use="Fit analyses, claims and drafts may only state what a passage from these files supports; the chat searches them."
          >
            <DocumentsPanel sampleAvailable={false} headingLevel={3} />
          </Section>

          <Section
            id="usage"
            lead="Tokens and estimated cost of your own AI actions on this server."
            source="Recorded by the server each time an AI step runs for you."
            use="Shown to you only; it does not change any answer."
          >
            <UsagePanel />
          </Section>

          <Section id="delete" lead="Start over, or leave nothing behind." danger>
            <DeleteAllData />
          </Section>
        </div>
      </div>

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
