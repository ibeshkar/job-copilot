// The design foundation in the development-only gallery: the palette of both colour schemes
// side by side (for reviewing the derived dark palette), type scale, icons, stages and the
// restyled Mantine defaults. Sample data only; nothing calls the API.
// Note: the swatches are the one place that sets colours inline. They read the values from
// src/theme/tokens.ts (nothing is written here): showing the tokens is this section's job.

"use client";

import {
  Button,
  Card,
  Checkbox,
  Drawer,
  Group,
  Menu,
  Modal,
  NativeSelect,
  Notification,
  Paper,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconBriefcase,
  IconCalendar,
  IconCheck,
  IconChevronDown,
  IconDots,
  IconFilter,
  IconMapPin,
  IconPlus,
  IconSearch,
} from "@tabler/icons-react";
import { useState, type CSSProperties, type ReactNode } from "react";

import {
  CompanyLogo,
  FilterMenu,
  Icon,
  PageHeader,
  SortMenu,
  SplitView,
  StageChip,
  StageDot,
} from "@/components";
import { BOARD_STAGES } from "@/theme";
import {
  contrast,
  stageTokenNames,
  stages,
  surfaces,
  toneNames,
  tones,
  type SchemeName,
  type SurfaceTokens,
} from "@/theme/tokens";

import classes from "./gallery.module.css";

const SCHEMES: SchemeName[] = ["light", "dark"];

/** Which surface each text-like token is shown on in the swatch table. */
const SHOWN_ON: Partial<Record<keyof SurfaceTokens, keyof SurfaceTokens>> = {
  heading: "surface",
  text: "surface",
  textSecondary: "surface",
  textMuted: "surface",
  accent: "surface",
  link: "surface",
  onPrimary: "primary",
  danger: "dangerBg",
  focus: "surface",
  borderStrong: "surface",
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={classes.section} aria-label={title}>
      <Title order={2} size="h3">
        {title}
      </Title>
      {children}
    </section>
  );
}

function swatch(background: string, color?: string): CSSProperties {
  return color ? { background, color } : { background };
}

function SurfaceSwatches() {
  const names = Object.keys(surfaces.light) as (keyof SurfaceTokens)[];
  return (
    <div className={classes.swatchTable} role="table" aria-label="Colour tokens, light and dark">
      <div className={classes.swatchRow} role="row">
        <span role="columnheader">Token</span>
        {SCHEMES.map((scheme) => (
          <span key={scheme} role="columnheader">
            {scheme === "light" ? "Light" : "Dark (derived)"}
          </span>
        ))}
      </div>
      {names.map((name) => (
        <div key={name} className={classes.swatchRow} role="row">
          <code role="cell">{name}</code>
          {SCHEMES.map((scheme) => {
            const s = surfaces[scheme];
            const on = SHOWN_ON[name];
            const value = s[name];
            return (
              <span key={scheme} role="cell" className={classes.swatchCell}>
                {on ? (
                  <span className={classes.chipSample} style={swatch(s[on], value)}>
                    Aa {contrast(value, s[on]).toFixed(1)}:1
                  </span>
                ) : (
                  <span className={classes.colourBox} style={swatch(value)} aria-hidden="true" />
                )}
                <code>{value}</code>
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function PairSwatches({
  title,
  pairs,
}: {
  title: string;
  pairs: (scheme: SchemeName) => { name: string; bg: string; fg: string; dot?: string }[];
}) {
  return (
    <div className={classes.pairGrid}>
      {SCHEMES.map((scheme) => (
        <div
          key={scheme}
          className={classes.pairPanel}
          style={swatch(surfaces[scheme].surface, surfaces[scheme].text)}
        >
          <p className={classes.pairTitle}>
            {title} · {scheme}
          </p>
          <div className={classes.pairList}>
            {pairs(scheme).map((pair) => (
              <span key={pair.name} className={classes.chipSample} style={swatch(pair.bg, pair.fg)}>
                {pair.dot ? (
                  <span className={classes.dotSample} style={swatch(pair.dot)} aria-hidden="true" />
                ) : null}
                {pair.name} {contrast(pair.fg, pair.bg).toFixed(1)}:1
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function Dialogs() {
  const [modal, setModal] = useState(false);
  const [drawer, setDrawer] = useState(false);
  return (
    <Group gap="sm">
      <Button variant="default" onClick={() => setModal(true)}>
        Open modal
      </Button>
      <Button variant="default" onClick={() => setDrawer(true)}>
        Open drawer
      </Button>
      <Modal opened={modal} onClose={() => setModal(false)} title="Move to Interview?">
        <Stack>
          <Text>Tidewater Labs — Senior Android Engineer moves from Applied to Interview.</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setModal(false)}>
              Cancel
            </Button>
            <Button onClick={() => setModal(false)}>Move</Button>
          </Group>
        </Stack>
      </Modal>
      <Drawer opened={drawer} onClose={() => setDrawer(false)} title="Job details" position="right">
        <Text>Drawer content uses the panel title style and the card surface.</Text>
      </Drawer>
    </Group>
  );
}

export function Foundation() {
  const [tab, setTab] = useState<string | null>("board");
  const [sortBy, setSortBy] = useState<"stage_date" | "company">("stage_date");
  const [waitingOnly, setWaitingOnly] = useState(false);
  const [splitKey, setSplitKey] = useState<string | null>("Android Engineer");
  return (
    <>
      <Section title="Palette: light and dark">
        <p className={classes.note}>
          Text tokens show a sample on the surface they are checked against, with the WCAG contrast
          ratio. tokens.test.ts checks every pair in both schemes.
        </p>
        <SurfaceSwatches />
        <PairSwatches
          title="Stages"
          pairs={(scheme) => stageTokenNames.map((name) => ({ name, ...stages[scheme][name] }))}
        />
        <PairSwatches
          title="Tones"
          pairs={(scheme) => toneNames.map((name) => ({ name, ...tones[scheme][name] }))}
        />
      </Section>

      <Section title="Type scale (Inter)">
        <Title order={1}>Page title 40/48</Title>
        <Title order={2}>Detail title 30/38</Title>
        <Title order={3}>Panel title 22/30</Title>
        <Title order={4}>Card title 18/24</Title>
        <Text size="md">
          Body 16/24 — the posting, the CV and letters keep a 70-character measure.
        </Text>
        <Text size="sm" c="dimmed">
          Metadata 14/20 · Applied <time dateTime="2026-12-09">9 Dec 2026</time> · 24 jobs
        </Text>
      </Section>

      <Section title="Icons (Tabler outline, stroke 1.8)">
        <Group gap="lg">
          {([16, 20, 22] as const).map((size) => (
            <Group key={size} gap={6}>
              <Icon icon={IconBriefcase} size={size} />
              <Icon icon={IconCalendar} size={size} />
              <Icon icon={IconMapPin} size={size} />
              <Text size="sm">{size} px</Text>
            </Group>
          ))}
        </Group>
      </Section>

      <Section title="StageDot and StageChip">
        <Group gap="xl">
          {BOARD_STAGES.map((stage, index) => (
            <StageDot
              key={stage}
              stage={stage}
              label={stage === "rejected" ? "Closed" : undefined}
              count={index + 1}
            />
          ))}
        </Group>
        <Group gap="sm">
          {BOARD_STAGES.map((stage) => (
            <StageChip key={stage} stage={stage} />
          ))}
          <StageChip
            stage="offer"
            label="Offer received"
            icon={<Icon icon={IconCheck} size={16} />}
          />
          <StageChip stage="applied" size="sm" />
        </Group>
        <Group gap="md">
          {BOARD_STAGES.map((stage) => (
            <StageDot key={stage} stage={stage} size="sm" />
          ))}
        </Group>
      </Section>

      <Section title="CompanyLogo (initials when there is no logo), FilterMenu, SortMenu">
        <Group gap="md">
          {["Wellenreiter Mode SE", "Kontor Bank AG", "Tidewater Labs", "Nordlicht", null].map(
            (name) => (
              <Group key={name ?? "unknown"} gap={8}>
                <CompanyLogo name={name} size={24} />
                <CompanyLogo name={name} />
                <CompanyLogo name={name} size={40} />
                <CompanyLogo name={name} size={48} />
                <Text size="sm">{name ?? "Not known yet"}</Text>
              </Group>
            ),
          )}
        </Group>
        <Group gap="sm">
          <FilterMenu
            title="Filter applications"
            activeCount={waitingOnly ? 1 : 0}
            onClear={() => setWaitingOnly(false)}
          >
            <Checkbox
              label="Only jobs waiting for my review"
              checked={waitingOnly}
              onChange={(event) => setWaitingOnly(event.currentTarget.checked)}
            />
          </FilterMenu>
          <SortMenu
            options={[
              { value: "stage_date", label: "Stage date (newest first)" },
              { value: "company", label: "Company (A to Z)" },
            ]}
            value={sortBy}
            onChange={setSortBy}
          />
        </Group>
      </Section>

      <Section title="SplitView (list ~39%, detail ~61%; one pane at a time under 960 px)">
        <SplitView
          listLabel="Example list"
          detailLabel="Example detail"
          selectedKey={splitKey}
          onBack={() => setSplitKey(null)}
          list={
            <Stack gap={6} p="sm">
              {["Android Engineer", "Kotlin Developer", "Mobile Lead"].map((role) => (
                <Button
                  key={role}
                  variant={splitKey === role ? "light" : "subtle"}
                  justify="flex-start"
                  data-split-key={role}
                  onClick={() => setSplitKey(role)}
                >
                  {role}
                </Button>
              ))}
            </Stack>
          }
          detail={splitKey ? <Text p="md">Details of {splitKey}.</Text> : null}
          emptyDetail={<Text p="md">Choose an item to read it here.</Text>}
        />
      </Section>

      <Section title="PageHeader v2 with tabs">
        <Tabs value={tab} onChange={setTab}>
          <PageHeader
            title="Applications"
            action={<Button leftSection={<Icon icon={IconPlus} />}>Add application</Button>}
            secondaryActions={<Button variant="default">Synced 2 min ago</Button>}
            tabs={
              <Tabs.List>
                <Tabs.Tab value="board">Board</Tabs.Tab>
                <Tabs.Tab value="list">List</Tabs.Tab>
              </Tabs.List>
            }
          />
        </Tabs>
      </Section>

      <Section title="Buttons (48 px, compact 40 px)">
        <Group gap="sm">
          <Button leftSection={<Icon icon={IconPlus} />}>Primary</Button>
          <Button variant="default">Secondary</Button>
          <Button variant="subtle">Subtle</Button>
          <Button disabled>Disabled</Button>
          <Button loading>Loading</Button>
        </Group>
        <Group gap="sm">
          <Button size="sm">Compact primary</Button>
          <Button
            size="sm"
            variant="default"
            leftSection={<Icon icon={IconFilter} />}
            rightSection={<Icon icon={IconChevronDown} size={16} />}
          >
            Filter
          </Button>
          <Button size="sm" variant="default" color="red">
            Delete
          </Button>
        </Group>
      </Section>

      <Section title="Inputs">
        <div className={classes.inputGrid}>
          <TextInput
            label="Job title"
            placeholder="Senior Android Engineer"
            leftSection={<Icon icon={IconSearch} />}
          />
          <Select
            label="Stage"
            data={["Saved", "Applied", "Interview", "Offer"]}
            defaultValue="Applied"
          />
          <NativeSelect label="Work mode" data={["Hybrid", "Remote", "On-site"]} />
          <TextInput label="With an error" defaultValue="x" error="Enter at least 3 characters." />
          <TextInput label="Compact (40 px)" size="sm" description="For toolbars and filters." />
        </div>
        <Checkbox label="Only jobs waiting for my review" defaultChecked />
      </Section>

      <Section title="Cards, panels, menus, tooltips">
        <div className={classes.cardGrid}>
          <Card>
            <Group justify="space-between" wrap="nowrap">
              <Text fw={650}>Kontor Bank AG</Text>
              <Menu>
                <Menu.Target>
                  <Button variant="subtle" size="sm" aria-label="Actions for Kontor Bank AG">
                    <Icon icon={IconDots} />
                  </Button>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Label>Move to…</Menu.Label>
                  <Menu.Item>Applied</Menu.Item>
                  <Menu.Item>Interview</Menu.Item>
                  <Menu.Divider />
                  <Menu.Item color="red">Delete</Menu.Item>
                </Menu.Dropdown>
              </Menu>
            </Group>
            <Title order={4}>Android Engineer</Title>
            <Text size="sm" c="dimmed">
              Berlin · Hybrid
            </Text>
          </Card>
          <Paper withBorder p="lg">
            <Title order={3}>Panel</Title>
            <Text>Panels use radius 14; cards use radius 10.</Text>
            <Tooltip label="Tooltips use the heading colour on the surface colour.">
              <Button variant="default" mt="sm">
                Hover or focus me
              </Button>
            </Tooltip>
          </Paper>
        </div>
        <Dialogs />
        <Notification title="Moved to Interview" withCloseButton={false}>
          Tidewater Labs — Senior Android Engineer. Undo is on the board.
        </Notification>
      </Section>

      <Section title="Table">
        <Table highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Company</Table.Th>
              <Table.Th>Role</Table.Th>
              <Table.Th>Stage</Table.Th>
              <Table.Th>Updated</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            <Table.Tr>
              <Table.Td>Nordlicht Mobility</Table.Td>
              <Table.Td>Senior Android Engineer</Table.Td>
              <Table.Td>
                <StageChip stage="interview" size="sm" />
              </Table.Td>
              <Table.Td>13 Dec</Table.Td>
            </Table.Tr>
            <Table.Tr>
              <Table.Td>Kontor Bank AG</Table.Td>
              <Table.Td>Android Engineer</Table.Td>
              <Table.Td>
                <StageChip stage="saved" size="sm" />
              </Table.Td>
              <Table.Td>10 Dec</Table.Td>
            </Table.Tr>
          </Table.Tbody>
        </Table>
      </Section>
    </>
  );
}
