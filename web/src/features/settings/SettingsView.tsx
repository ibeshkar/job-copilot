// What: the settings page in six sections (a list of them on the left): Account (sign-out,
//       theme), AI model and key (offline mode, AI service, web search, the model in use),
//       Tools (the copilot's tool switches), Company logos, Gmail (connection, token
//       encryption) and Data and privacy (tracing, what is stored, usage, job sources).
// Why: the user can see at a glance why a feature is or is not available. Only booleans and
//      public names come from the server; there is no field for a key on this page because
//      keys are set by whoever runs the server. The model is read-only for the same reason.
// Used by: src/app/(app)/settings/page.tsx.

"use client";

import {
  Button,
  SegmentedControl,
  Select,
  Skeleton,
  Switch,
  Table,
  Text,
  Title,
  useMantineColorScheme,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertTriangle,
  IconBrandGmail,
  IconCheck,
  IconCpu,
  IconMinus,
  IconPhoto,
  IconShieldLock,
  IconTool,
  IconUserCircle,
  type TablerIcon,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, type ReactNode } from "react";

import { ErrorAlert, Icon, LinkButton, PageHeader, StatusBadge } from "@/components";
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

import { useSetTimezone, useTimezone } from "../discovery/api";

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

/** The sections, in order (also the list on the left). */
export const SETTINGS_SECTIONS = [
  { id: "account", title: "Account", icon: IconUserCircle },
  { id: "model", title: "AI model and key", icon: IconCpu },
  { id: "tools", title: "Tools", icon: IconTool },
  { id: "logos", title: "Company logos", icon: IconPhoto },
  { id: "gmail", title: "Gmail", icon: IconBrandGmail },
  { id: "privacy", title: "Data and privacy", icon: IconShieldLock },
] as const satisfies readonly { id: string; title: string; icon: TablerIcon }[];

type SectionId = (typeof SETTINGS_SECTIONS)[number]["id"];

function Section({ id, lead, children }: { id: SectionId; lead?: string; children: ReactNode }) {
  const section = SETTINGS_SECTIONS.find((candidate) => candidate.id === id)!;
  return (
    <section
      id={id}
      className={classes.section}
      aria-labelledby={`${id}-title`}
      data-testid={`settings-${id}`}
    >
      <div className={classes.sectionHead}>
        <span className={classes.sectionIcon} aria-hidden="true">
          <Icon icon={section.icon} size={22} />
        </span>
        <div className={classes.sectionHeading}>
          <Title order={2} size="h3" id={`${id}-title`} className={classes.sectionTitle}>
            {section.title}
          </Title>
          {lead ? <p className={classes.sectionLead}>{lead}</p> : null}
        </div>
      </div>
      {children}
    </section>
  );
}

type Row = ReturnType<typeof integrationRows>[number];

/** Status rows of the server (offline mode first when asked for). */
function StatusRows({
  status,
  aiKey,
  ids,
  withOffline = false,
}: {
  status: ServerStatus;
  aiKey?: AiKeyStatus | undefined;
  ids: readonly Row["id"][];
  withOffline?: boolean;
}) {
  return (
    <ul className={classes.rows}>
      {withOffline ? (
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
      ) : null}
      {integrationRows(status)
        .filter((row) => ids.includes(row.id))
        .map((row) => (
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
            </div>
            <StateLabel state={row.state}>{row.stateLabel}</StateLabel>
          </li>
        ))}
    </ul>
  );
}

/** Loading and error state of the server's status inside a section. */
function StatusBlock({
  status,
  quiet = false,
  children,
}: {
  /** Leave the error to the first section that shows the status (it offers Try again). */
  quiet?: boolean;
  status: {
    error: ApiError | null;
    isPending: boolean;
    isFetching: boolean;
    refetch: () => unknown;
  };
  children: ReactNode;
}) {
  return (
    <>
      <ErrorAlert
        error={quiet ? null : status.error}
        title="Couldn't load the server's status"
        onRetry={() => void status.refetch()}
        retrying={status.isFetching}
      />
      {status.isPending ? (
        <Skeleton height={120} role="status" aria-label="Loading the server's status" />
      ) : null}
      {children}
    </>
  );
}

function StateLabel({ state, children }: { state: IntegrationState; children: ReactNode }) {
  return (
    <span className={classes.state} data-state={state}>
      <Icon
        icon={state === "ready" ? IconCheck : state === "limited" ? IconAlertTriangle : IconMinus}
        size={14}
      />
      {children}
    </span>
  );
}

/** Every IANA zone the browser knows, with the current one first if it is missing. */
function timezoneChoices(current: string | undefined): string[] {
  let zones: string[] = [];
  try {
    zones = Intl.supportedValuesOf("timeZone");
  } catch {
    zones = [];
  }
  if (current && !zones.includes(current)) zones = [current, ...zones];
  return zones;
}

/** The timezone daily saved searches run in ("07:00" means 07:00 there). */
function TimezoneSetting() {
  const timezone = useTimezone();
  const save = useSetTimezone();
  const current = timezone.data?.timezone;
  return (
    <div className={classes.timezoneSetting} data-testid="timezone-setting">
      <Select
        label="Timezone for daily searches"
        description={
          timezone.data?.default
            ? "Not chosen yet: daily searches run in Europe/Berlin time."
            : "A saved search checked daily at 07:00 runs at 07:00 in this zone."
        }
        data={timezoneChoices(current)}
        value={current ?? null}
        onChange={(value) => {
          if (value && value !== current) save.mutate(value);
        }}
        searchable
        allowDeselect={false}
        disabled={!timezone.data || save.isPending}
        maxDropdownHeight={280}
        comboboxProps={{ withinPortal: true }}
      />
      <ErrorAlert
        error={timezone.error}
        title="Couldn't load the timezone"
        onRetry={() => void timezone.refetch()}
        retrying={timezone.isFetching}
      />
      <ErrorAlert error={save.error} title="Couldn't change the timezone" />
    </div>
  );
}

function AccountSection() {
  const user = useUser();
  const signOut = useSignOut({
    // A full navigation: nothing of the signed-in app stays in memory.
    onSignedOut: () => window.location.assign(LOGIN_PATH),
  });
  return (
    <Section
      id="account"
      lead="Who is signed in, how the app looks in this browser, and your timezone."
    >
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
      </div>
      <ThemeSetting />
      <TimezoneSetting />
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

function ThemeSetting() {
  const { colorScheme, setColorScheme } = useMantineColorScheme();
  const labelId = useId();
  return (
    <div className={classes.setting}>
      <Text id={labelId} size="sm" fw={600} mb={4}>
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
      <Text size="xs" c="dimmed" mt={4}>
        Remembered in this browser.
      </Text>
    </div>
  );
}

function ModelDetails({ model, status }: { model: ModelInfo; status: ServerStatus | undefined }) {
  return (
    <div className={classes.setting} data-testid="settings-model-details">
      <h3 className={classes.subTitle}>The model in use</h3>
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
    </div>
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
        description="Your account, the AI model, tools, logos, Gmail, and what happens to your data."
      />
      <div className={classes.layout}>
        <nav aria-label="Settings sections" className={classes.tocNav}>
          <ul className={classes.toc}>
            {SETTINGS_SECTIONS.map((section) => (
              <li key={section.id}>
                <a href={`#${section.id}`}>
                  <Icon icon={section.icon} size={20} />
                  {section.title}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className={classes.content}>
          <AccountSection />

          <Section
            id="model"
            lead="What every AI step on this server runs with. Keys and the model are set by whoever runs the server: they are never shown and can't be entered here."
          >
            <StatusBlock status={status}>
              {status.data ? (
                <StatusRows
                  status={status.data}
                  aiKey={aiKey.data}
                  ids={["ai", "web_search"]}
                  withOffline
                />
              ) : null}
            </StatusBlock>
            <ErrorAlert
              error={model.error}
              title="Couldn't load the model settings"
              onRetry={() => void model.refetch()}
              retrying={model.isFetching}
            />
            {model.data ? <ModelDetails model={model.data} status={status.data} /> : null}
          </Section>

          <ErrorAlert
            error={tools.error}
            title="Couldn't load the copilot tools"
            onRetry={() => void tools.refetch()}
            retrying={tools.isFetching}
          />
          {tools.data ? <ToolsSection tools={tools.data} /> : null}

          <Section id="logos" lead="Employer logos on cards and pages, or initials instead.">
            <CompanyLogosSetting />
          </Section>

          <Section
            id="gmail"
            lead="Reading application emails to move your cards. Connecting, the label and the period are managed in the Inbox."
          >
            <StatusBlock status={status} quiet>
              {status.data ? (
                <StatusRows status={status.data} ids={["gmail", "token_encryption"]} />
              ) : null}
            </StatusBlock>
            <div className={classes.links}>
              <LinkButton href="/gmail?view=settings" variant="default">
                Gmail connection
              </LinkButton>
            </div>
          </Section>

          <Section
            id="privacy"
            lead="What is kept about you, what your AI steps cost, and what this server records."
          >
            <StatusBlock status={status} quiet>
              {status.data ? <StatusRows status={status.data} ids={["tracing"]} /> : null}
            </StatusBlock>
            <div className={classes.links}>
              <LinkButton href="/memory" variant="default">
                What is stored about me
              </LinkButton>
              <LinkButton href="/memory#usage" variant="default">
                Usage and cost
              </LinkButton>
              <LinkButton href="/jobs/sources" variant="default">
                Job sources
              </LinkButton>
              <LinkButton href="/welcome" variant="default">
                Setup steps
              </LinkButton>
              <LinkButton href="/memory#delete" variant="subtle" color="red">
                Delete all my data
              </LinkButton>
            </div>
          </Section>
        </div>
      </div>
    </>
  );
}
