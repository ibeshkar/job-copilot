// What: the settings page: account and sign-out, light or dark theme, company logos, what
//       this server has set up (offline mode, AI, web search, Gmail), the model in use, the
//       copilot's tool switches, and links to the pages where mailbox and job sources are
//       managed.
// Why: the user can see at a glance why a feature is or is not available. Only booleans and
//      public names come from the server; there is no field for a key on this page because
//      keys are set by whoever runs the server. The model is read-only for the same reason.
// Used by: src/app/(app)/settings/page.tsx.

"use client";

import {
  Button,
  SegmentedControl,
  Skeleton,
  Switch,
  Table,
  Text,
  Title,
  useMantineColorScheme,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconCheck, IconMinus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, type ReactNode } from "react";

import { ErrorAlert, LinkButton, PageHeader, StatusBadge } from "@/components";
import {
  useAiKeyStatus,
  useAuthStatus,
  useDisplaySettings,
  useLogoKey,
  useSignOut,
  useUser,
  type DisplaySettings,
} from "@/hooks";
import { api, queryKeys, toApiError, unwrap, type ApiError } from "@/lib/api";
import { LOGIN_PATH } from "@/lib/routes";

import {
  fetchModel,
  fetchStatus,
  fetchTools,
  saveTools,
  settingsKeys,
  type AiKeyStatus,
  type ModelInfo,
  type ServerStatus,
  type Tool,
} from "./api";
import classes from "./settings.module.css";
import {
  enabledAfterToggle,
  formatPrice,
  integrationRows,
  toolLabel,
  toolsAtDefaults,
  type IntegrationState,
} from "./settings-model";

function Section({
  id,
  title,
  lead,
  children,
}: {
  id: string;
  title: string;
  lead?: string;
  children: ReactNode;
}) {
  return (
    <section
      className={classes.section}
      aria-labelledby={`${id}-title`}
      data-testid={`settings-${id}`}
    >
      <Title order={2} size="h3" id={`${id}-title`} className={classes.sectionTitle}>
        {title}
      </Title>
      {lead ? <p className={classes.sectionLead}>{lead}</p> : <div style={{ height: 12 }} />}
      {children}
    </section>
  );
}

function StateLabel({ state, children }: { state: IntegrationState; children: ReactNode }) {
  return (
    <span className={classes.state} data-state={state}>
      {state === "ready" ? (
        <IconCheck size={12} aria-hidden="true" />
      ) : state === "limited" ? (
        <IconAlertTriangle size={12} aria-hidden="true" />
      ) : (
        <IconMinus size={12} aria-hidden="true" />
      )}
      {children}
    </span>
  );
}

function AccountSection() {
  const user = useUser();
  const signOut = useSignOut({
    // A full navigation: nothing of the signed-in app stays in memory.
    onSignedOut: () => window.location.assign(LOGIN_PATH),
  });
  return (
    <Section id="account" title="Account">
      <dl className={classes.facts}>
        <dt>Name</dt>
        <dd>{user.display_name || "Not set"}</dd>
        <dt>Email</dt>
        <dd>{user.email}</dd>
      </dl>
      <ErrorAlert error={signOut.error} title="Couldn't sign out" />
      <div className={classes.links}>
        <Button variant="default" onClick={() => signOut.mutate()} loading={signOut.isPending}>
          Sign out
        </Button>
        <LinkButton href="/memory" variant="subtle">
          What is stored about me
        </LinkButton>
      </div>
    </Section>
  );
}

/** Why logos can't be switched on here, or null when they can. */
export function logoSwitchBlocked(key: string | null, offline: boolean | undefined): string | null {
  if (offline) return "Not in offline mode: logos are never loaded, initials are shown.";
  if (key === null)
    return "Logos are not set up on this server, so initials are shown (see the README).";
  return null;
}

function CompanyLogosSetting() {
  const queryClient = useQueryClient();
  const key = useLogoKey();
  const offline = useAuthStatus().data?.offline_mode;
  const blocked = logoSwitchBlocked(key, offline);
  const display = useDisplaySettings(blocked === null && offline === false);
  const save = useMutation<DisplaySettings, ApiError, boolean>({
    mutationFn: async (company_logos) => {
      try {
        return unwrap(await api.PUT("/api/v1/settings/display", { body: { company_logos } }));
      } catch (error) {
        throw toApiError(error);
      }
    },
    onSuccess: (next) => queryClient.setQueryData(queryKeys.display, next),
  });
  const on = blocked === null && (display.data?.company_logos ?? true);
  return (
    <div className={classes.logoSetting}>
      <Switch
        checked={on}
        disabled={blocked !== null || display.isPending || save.isPending}
        onChange={(event) => save.mutate(event.currentTarget.checked)}
        label="Show company logos (loaded from Logo.dev)"
        description={[
          "Your browser asks Logo.dev for each employer's logo, which tells Logo.dev your IP address and the employer's web domain, nothing else. Off: initials instead. Saved for your account.",
          blocked ?? "",
        ]
          .filter(Boolean)
          .join(" ")}
        data-testid="company-logos-switch"
      />
      <ErrorAlert error={save.error} title="The logo setting was not saved" />
    </div>
  );
}

function AppearanceSection() {
  const { colorScheme, setColorScheme } = useMantineColorScheme();
  const labelId = useId();
  return (
    <Section
      id="appearance"
      title="Appearance"
      lead="Light, dark, or the same as your device (remembered in this browser), and company logos."
    >
      <Text id={labelId} size="sm" fw={500} mb={4}>
        Theme
      </Text>
      <SegmentedControl
        aria-labelledby={labelId}
        value={colorScheme}
        onChange={(value) => setColorScheme(value as "light" | "dark" | "auto")}
        data={[
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
          { value: "auto", label: "Same as device" },
        ]}
      />
      <CompanyLogosSetting />
    </Section>
  );
}

function ServerSection({
  status,
  aiKey,
}: {
  status: ServerStatus;
  aiKey: AiKeyStatus | undefined;
}) {
  return (
    <Section
      id="server"
      title="This server"
      lead="What the person who runs this Job-Copilot server has set up. Keys are never shown and can't be entered here."
    >
      <ul className={classes.rows}>
        <li className={classes.row} data-testid="status-offline">
          <div className={classes.rowText}>
            <p className={classes.rowName}>Offline demo mode</p>
            <p className={classes.rowNote}>
              {status.offline_mode
                ? "On. AI answers, web results and mailbox data come from built-in sample data. Nothing is sent to an outside service and nothing costs money."
                : "Off. AI steps and searches use the real services this server is set up with."}
            </p>
          </div>
          {status.offline_mode ? (
            <StatusBadge kind="origin" value="fixture" label="On: sample data" />
          ) : (
            <StatusBadge kind="origin" value="live" label="Off: live" />
          )}
        </li>
        {integrationRows(status).map((row) => (
          <li key={row.id} className={classes.row} data-testid={`status-${row.id}`}>
            <div className={classes.rowText}>
              <p className={classes.rowName}>{row.name}</p>
              <p className={classes.rowNote}>
                {row.purpose}
                {row.note ? ` ${row.note}` : ""}
              </p>
              {row.id === "ai" && aiKey && !status.offline_mode ? (
                <p className={classes.rowNote} role="status">
                  Key check: {aiKey.ok ? "the AI service accepts the server's key." : aiKey.message}
                </p>
              ) : null}
              {row.href ? (
                <LinkButton href={row.href} variant="subtle" size="compact-sm" mt={4}>
                  {row.hrefLabel}
                </LinkButton>
              ) : null}
            </div>
            <StateLabel state={row.state}>{row.stateLabel}</StateLabel>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function ModelSection({ model, status }: { model: ModelInfo; status: ServerStatus | undefined }) {
  return (
    <Section
      id="model"
      title="AI model"
      lead="The model every AI step on this server runs with. It is a setting of the server, chosen by its administrator, so it can't be changed here."
    >
      <dl className={classes.facts}>
        <dt>Model</dt>
        <dd data-testid="model-name">{model.model}</dd>
        <dt>Temperature</dt>
        <dd>{model.temperature}</dd>
        <dt>Longest answer</dt>
        <dd>{model.max_tokens.toLocaleString("en")} tokens</dd>
      </dl>
      {status?.offline_mode ? (
        <Text size="sm" mb="sm" role="note">
          Offline demo mode is on: answers come from built-in stand-ins ({status.model}), not from
          this model.
        </Text>
      ) : null}
      {model.choices.length > 0 ? (
        <Table.ScrollContainer minWidth={460}>
          <Table withRowBorders verticalSpacing={6}>
            <Table.Caption>
              Models the administrator can choose from, with list prices.
            </Table.Caption>
            <Table.Thead>
              <Table.Tr>
                <Table.Th scope="col">Model</Table.Th>
                <Table.Th scope="col" className={classes.numeric}>
                  Input, per 1M tokens
                </Table.Th>
                <Table.Th scope="col" className={classes.numeric}>
                  Output, per 1M tokens
                </Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {model.choices.map((choice) => (
                <Table.Tr key={choice.id}>
                  <Table.Th scope="row">
                    {choice.id}
                    {choice.id === model.model ? " (in use)" : ""}
                  </Table.Th>
                  <Table.Td className={classes.numeric}>
                    {formatPrice(choice.input_usd_per_million)}
                  </Table.Td>
                  <Table.Td className={classes.numeric}>
                    {formatPrice(choice.output_usd_per_million)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      ) : null}
    </Section>
  );
}

function ToolsSection({ tools }: { tools: Tool[] }) {
  const queryClient = useQueryClient();
  const save = useMutation<Tool[], ApiError, string[] | null>({
    mutationFn: (enabled) => saveTools(enabled),
    onSuccess: (next, enabled) => {
      queryClient.setQueryData(settingsKeys.tools, next);
      if (enabled === null)
        notifications.show({ message: "Copilot tools are back to the defaults." });
    },
    onError: () => void queryClient.invalidateQueries({ queryKey: settingsKeys.tools }),
  });
  return (
    <Section
      id="tools"
      title="Copilot tools"
      lead="What the copilot chat may use when it answers you. Your choice is saved for your account and applies to new messages."
    >
      <ul className={classes.rows}>
        {tools.map((tool) => (
          <li key={tool.name} className={classes.row}>
            <Switch
              checked={tool.available && tool.enabled}
              disabled={!tool.available || save.isPending}
              onChange={(event) =>
                save.mutate(enabledAfterToggle(tools, tool.name, event.currentTarget.checked))
              }
              label={toolLabel(tool.label)}
              description={[
                tool.description,
                tool.needs_approval ? "Asks you before it acts." : "",
                tool.available ? "" : "Not available: this server lacks what the tool needs.",
              ]
                .filter(Boolean)
                .join(" ")}
            />
          </li>
        ))}
      </ul>
      <ErrorAlert error={save.error} title="The tool switches were not saved" />
      <div className={classes.links}>
        <Button
          variant="default"
          size="compact-sm"
          onClick={() => save.mutate(null)}
          disabled={toolsAtDefaults(tools) || save.isPending}
        >
          Reset to defaults
        </Button>
        <LinkButton href="/chat" variant="subtle" size="compact-sm">
          Copilot Chat
        </LinkButton>
      </div>
    </Section>
  );
}

export function SettingsView() {
  const status = useQuery<ServerStatus, ApiError>({
    queryKey: settingsKeys.status,
    queryFn: ({ signal }) => fetchStatus(signal),
  });
  const aiKey = useAiKeyStatus();
  const model = useQuery<ModelInfo, ApiError>({
    queryKey: settingsKeys.model,
    queryFn: ({ signal }) => fetchModel(signal),
  });
  const tools = useQuery<Tool[], ApiError>({
    queryKey: settingsKeys.tools,
    queryFn: ({ signal }) => fetchTools(signal),
  });

  return (
    <>
      <PageHeader
        title="Settings"
        description="Your account, how the app looks, and what this server is set up to do."
      />
      <AccountSection />
      <AppearanceSection />

      <ErrorAlert
        error={status.error}
        title="Couldn't load the server's status"
        onRetry={() => void status.refetch()}
        retrying={status.isFetching}
      />
      {status.isPending ? (
        <Skeleton
          height={220}
          maw="52rem"
          mb="lg"
          role="status"
          aria-label="Loading the server's status"
        />
      ) : null}
      {status.data ? <ServerSection status={status.data} aiKey={aiKey.data} /> : null}

      <ErrorAlert
        error={model.error}
        title="Couldn't load the model settings"
        onRetry={() => void model.refetch()}
        retrying={model.isFetching}
      />
      {model.data ? <ModelSection model={model.data} status={status.data} /> : null}

      <ErrorAlert
        error={tools.error}
        title="Couldn't load the copilot tools"
        onRetry={() => void tools.refetch()}
        retrying={tools.isFetching}
      />
      {tools.data ? <ToolsSection tools={tools.data} /> : null}

      <Section
        id="connections"
        title="Connections and data"
        lead="These are managed on their own pages."
      >
        <div className={classes.links}>
          <LinkButton href="/gmail" variant="default">
            Gmail connection
          </LinkButton>
          <LinkButton href="/jobs/sources" variant="default">
            Job sources
          </LinkButton>
          <LinkButton href="/memory#usage" variant="default">
            Usage and cost
          </LinkButton>
          <LinkButton href="/welcome" variant="default">
            Setup steps
          </LinkButton>
        </div>
      </Section>
    </>
  );
}
