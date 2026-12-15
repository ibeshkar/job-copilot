// What: the source setup screen (/jobs/sources) — the live sources (Arbeitnow, Adzuna with the
//       server's key, the Bundesagentur's Jobsuche off by default, company boards on
//       Greenhouse) and "Daily alerts from job portals": LinkedIn, Stepstone, XING and Indeed,
//       which have no search API available to this app.
// Why: the screen says for each source what the API reports: how it may be accessed, what it
//      covers, how to credit it. For the portals it is plain about what is NOT there (no
//      integrated live search; for XING not even verified terms) and offers the two honest
//      things instead: importing that portal's job-alert emails, each with its own opt-in,
//      and a link the user opens to continue searching on the portal — navigation, never a
//      search result. In offline mode the sample alert emails can be imported as fixtures.
//      Adzuna shows whether the server has a key and how much of its monthly call budget is
//      used; the Bundesagentur card says why it is off until the user switches it on (its terms
//      of use, quoted by the server).
// Used by: src/app/(app)/jobs/sources/page.tsx.

"use client";

import { Badge, Button, Skeleton, Switch, Table, TextInput, Title } from "@mantine/core";
import {
  IconAlertTriangle,
  IconBuilding,
  IconKey,
  IconMail,
  IconPlugConnected,
} from "@tabler/icons-react";
import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";

import { ConfirmDialog, ErrorAlert, ExternalLink, Icon, StatusBadge } from "@/components";
import badgeClasses from "@/components/StatusBadge.module.css";
import { useAuthStatus } from "@/hooks";

import { useGmailStatus } from "../gmail/queries";

import { usePortalLinks, useSearches, useSourceMutations, useSources } from "./api";
import { EMPTY_FORM, formToCriteria, isEmptyCriteria } from "./criteria";
import classes from "./discovery.module.css";
import {
  accessLabel,
  alertResultLabel,
  countLabel,
  formatDate,
  formatDateTime,
  portalName,
} from "./labels";
import type { AlertFixtureImport, PortalLink, PortalName, Source, Sources } from "./types";

const NO_CRITERIA = formToCriteria(EMPTY_FORM);
const PORTALS: readonly PortalName[] = ["linkedin", "stepstone", "xing", "indeed"];

function isPortal(value: string): value is PortalName {
  return (PORTALS as readonly string[]).includes(value);
}

function AccessBadge({ source }: { source: Source }) {
  return (
    <Badge
      className={badgeClasses.badge}
      data-tone={source.access_verified ? "neutral" : "amber"}
      leftSection={
        source.access_verified ? (
          <Icon icon={IconPlugConnected} size={16} />
        ) : (
          <Icon icon={IconAlertTriangle} size={16} />
        )
      }
      data-testid="access-badge"
    >
      {accessLabel(source)}
    </Badge>
  );
}

/** What every source card says: coverage, permitted use, when it was checked, the credit. */
function SourceFacts({ source }: { source: Source }) {
  const checked = formatDate(source.verified_on, { timeZone: "UTC" }) ?? source.verified_on;
  return (
    <>
      <dl className={classes.facts}>
        <div>
          <dt>Covers</dt>
          <dd>{source.coverage}</dd>
        </div>
        <div>
          <dt>Permitted use</dt>
          <dd>{source.permitted_use}</dd>
        </div>
      </dl>
      <p className={classes.muted}>
        {source.access_verified
          ? `Access checked against the provider's own pages on ${checked}.`
          : `Checked on ${checked}: the provider's pages could not be opened, so this is an assumption, not a verified fact.`}{" "}
        <ExternalLink href={source.docs_url}>Provider documentation</ExternalLink>
      </p>
      <p className={classes.muted} data-testid="attribution">
        Credit: {source.attribution.text}{" "}
        <ExternalLink href={source.attribution.url}>{source.attribution.name}</ExternalLink>
      </p>
    </>
  );
}

function FetchState({ source }: { source: Source }) {
  return (
    <p className={classes.text}>
      Last successful fetch:{" "}
      {source.last_success_at ? (
        <>
          <time dateTime={source.last_success_at}>{formatDateTime(source.last_success_at)}</time>
          {source.last_result_count !== null && source.last_result_count !== undefined
            ? ` (${countLabel(source.last_result_count, "listing")})`
            : ""}
        </>
      ) : (
        <span className={classes.missing}>none yet</span>
      )}
      {source.last_error ? (
        <>
          {" · "}Last problem
          {source.last_error_at ? ` (${formatDateTime(source.last_error_at)})` : ""}:{" "}
          {source.last_error}
        </>
      ) : null}
      {source.backoff_until ? (
        <>
          {" · "}Paused by the source until{" "}
          <time dateTime={source.backoff_until}>{formatDateTime(source.backoff_until)}</time>
        </>
      ) : null}
    </p>
  );
}

function SourceCard({
  title,
  testId,
  badges,
  children,
}: {
  title: string;
  testId: string;
  badges?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className={classes.panel} data-testid={testId} aria-label={title}>
      <div className={classes.panelHeader}>
        <Title order={3} size="h4" className={classes.heading}>
          {title}
        </Title>
        <div className={classes.inline}>{badges}</div>
      </div>
      {children}
    </section>
  );
}

function ArbeitnowCard({ source }: { source: Source }) {
  const { setArbeitnow } = useSourceMutations();
  const enabled = setArbeitnow.isPending ? setArbeitnow.variables : Boolean(source.enabled);
  return (
    <SourceCard
      title={source.name}
      testId="source-arbeitnow"
      badges={
        <>
          <AccessBadge source={source} />
          <StatusBadge kind="origin" value={source.data_origin} />
        </>
      }
    >
      <Switch
        label="Search Arbeitnow"
        description="A general job board, searched live without a key."
        checked={enabled}
        onChange={(event) => setArbeitnow.mutate(event.currentTarget.checked)}
        disabled={setArbeitnow.isPending}
      />
      <ErrorAlert error={setArbeitnow.error} title="Couldn't change Arbeitnow" />
      <FetchState source={source} />
      <SourceFacts source={source} />
    </SourceCard>
  );
}

/** Adzuna: searched with the server's free key, within a monthly call budget. */
function AdzunaCard({ source }: { source: Source }) {
  const { setAdzuna } = useSourceMutations();
  const enabled = setAdzuna.isPending ? setAdzuna.variables : Boolean(source.enabled);
  const configured = source.configured === true;
  const used = source.calls_used ?? 0;
  const budget = source.calls_budget ?? 0;
  const exhausted = configured && budget > 0 && used >= budget;
  const resets = formatDate(source.budget_resets_on, { timeZone: "UTC" });
  return (
    <SourceCard
      title={source.name}
      testId="source-adzuna"
      badges={
        <>
          <AccessBadge source={source} />
          <Badge
            className={badgeClasses.badge}
            data-tone={configured ? "neutral" : "amber"}
            leftSection={<Icon icon={IconKey} size={16} />}
            data-testid="adzuna-configured"
          >
            {configured ? "Key configured" : "Not configured"}
          </Badge>
          <StatusBadge kind="origin" value={source.data_origin} />
        </>
      }
    >
      <Switch
        label="Search Adzuna"
        description={
          configured
            ? "A job search engine that collects ads from many sites, searched with the server's key."
            : "Needs the server's Adzuna key first: until then Adzuna is skipped."
        }
        checked={enabled}
        onChange={(event) => setAdzuna.mutate(event.currentTarget.checked)}
        disabled={setAdzuna.isPending}
      />
      <ErrorAlert error={setAdzuna.error} title="Couldn't change Adzuna" />
      {configured ? (
        <p className={classes.text} data-testid="adzuna-budget">
          {used} of {budget} calls used this month
          {resets ? ` · the count starts again on ${resets}` : ""}.
          {exhausted ? " Monthly limit reached: Adzuna is asked again from the 1st." : ""} Every
          page of results is one call, for all users of this server together.
        </p>
      ) : (
        <div className={classes.notice} data-tone="amber" data-testid="adzuna-setup">
          <p>
            <strong>Not configured.</strong> The person who runs this server adds the key; it is
            never entered in the browser.
          </p>
          <ol className={classes.bulletList}>
            <li>
              Register for free at{" "}
              <ExternalLink href={source.docs_url}>developer.adzuna.com</ExternalLink> and open the
              dashboard&apos;s API access details.
            </li>
            <li>
              Put the Application ID and Application Key in the server&apos;s <code>.env</code> as{" "}
              <code>ADZUNA_APP_ID</code> and <code>ADZUNA_APP_KEY</code>.
            </li>
            <li>Restart the server. This card then says “Key configured”.</li>
          </ol>
        </div>
      )}
      <FetchState source={source} />
      <SourceFacts source={source} />
      {source.terms_url ? (
        <p className={classes.muted}>
          <ExternalLink href={source.terms_url}>Adzuna API terms of service</ExternalLink>
        </p>
      ) : null}
    </SourceCard>
  );
}

/** The Bundesagentur's Jobsuche: no official API, off until the user switches it on. */
function ArbeitsagenturCard({ source }: { source: Source }) {
  const { setArbeitsagentur } = useSourceMutations();
  const enabled = setArbeitsagentur.isPending
    ? setArbeitsagentur.variables
    : Boolean(source.enabled);
  return (
    <SourceCard
      title={source.name}
      testId="source-arbeitsagentur"
      badges={
        <>
          <AccessBadge source={source} />
          <Badge className={badgeClasses.badge} data-tone="amber" data-testid="off-by-default">
            Off by default
          </Badge>
          <StatusBadge kind="origin" value={source.data_origin} />
        </>
      }
    >
      <p className={classes.notice} data-tone="amber" data-testid="arbeitsagentur-terms">
        <strong>Read this before switching it on.</strong> {source.permitted_use}
      </p>
      <Switch
        label="Search the Bundesagentur's Jobsuche"
        description="Your choice: switch it on only if you accept using an interface the Bundesagentur has not authorised. It can stop working or be blocked at any time."
        checked={enabled}
        onChange={(event) => setArbeitsagentur.mutate(event.currentTarget.checked)}
        disabled={setArbeitsagentur.isPending}
      />
      <ErrorAlert error={setArbeitsagentur.error} title="Couldn't change the Bundesagentur" />
      <FetchState source={source} />
      <dl className={classes.facts}>
        <div>
          <dt>Covers</dt>
          <dd>{source.coverage}</dd>
        </div>
      </dl>
      <p className={classes.muted}>
        Terms checked on {formatDate(source.verified_on, { timeZone: "UTC" }) ?? source.verified_on}
        .{" "}
        {source.terms_url ? (
          <ExternalLink href={source.terms_url}>Terms of use (German)</ExternalLink>
        ) : null}{" "}
        <ExternalLink href={source.docs_url}>bundesAPI documentation</ExternalLink>
      </p>
      <p className={classes.muted} data-testid="attribution">
        Credit: {source.attribution.text}{" "}
        <ExternalLink href={source.attribution.url}>{source.attribution.name}</ExternalLink>
      </p>
    </SourceCard>
  );
}

function BoardRow({ source }: { source: Source }) {
  const { setBoard, removeBoard } = useSourceMutations();
  const [confirming, setConfirming] = useState(false);
  const token = source.board_token ?? "";
  const label = source.company ?? token;
  const enabled = setBoard.isPending ? setBoard.variables.enabled : Boolean(source.enabled);
  return (
    <li className={classes.boardRow} data-testid="greenhouse-board" data-board-token={token}>
      <div>
        <p className={classes.sourceName}>{source.name}</p>
        <p className={classes.muted}>
          <strong>Company-specific coverage.</strong> {source.coverage}
        </p>
        <FetchState source={source} />
        <ErrorAlert error={setBoard.error} title="Couldn't change this board" />
      </div>
      <div className={classes.inline}>
        <Switch
          label={`Search ${label}`}
          checked={enabled}
          onChange={(event) =>
            setBoard.mutate({ boardToken: token, enabled: event.currentTarget.checked })
          }
          disabled={setBoard.isPending}
        />
        <Button
          variant="subtle"
          size="xs"
          onClick={() => setConfirming(true)}
          aria-label={`Remove the board of ${label}`}
        >
          Remove
        </Button>
      </div>
      <ConfirmDialog
        opened={confirming}
        onClose={() => {
          setConfirming(false);
          removeBoard.reset();
        }}
        onConfirm={() => removeBoard.mutate(token, { onSuccess: () => setConfirming(false) })}
        title="Remove this company board?"
        confirmLabel="Remove board"
        danger
        loading={removeBoard.isPending}
        error={removeBoard.error}
      >
        The board of <strong>{label}</strong> is no longer searched. Listings already found stay in
        your saved and imported listings.
      </ConfirmDialog>
    </li>
  );
}

function GreenhouseCard({ sources }: { sources: Sources }) {
  const { addBoard } = useSourceMutations();
  const [token, setToken] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const setup = sources.greenhouse;
  const boards = sources.sources.filter((source) => source.source === "greenhouse");

  const submit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const value = token.trim();
    setAdded(null);
    let pattern: RegExp | null = null;
    try {
      pattern = new RegExp(setup.token_pattern);
    } catch {
      pattern = null; // the server validates anyway
    }
    if (!value) {
      setFieldError("Enter the board name from the company's Greenhouse careers link.");
      return;
    }
    if (pattern && !pattern.test(value)) {
      setFieldError("Use the board name from the careers link: letters, digits, - or _.");
      return;
    }
    setFieldError(null);
    addBoard.mutate(value, {
      onSuccess: (source) => {
        setToken("");
        setAdded(`Added: ${source.name}. ${source.coverage}`);
      },
      onError: (error) => {
        // The messages belong to the one field of this form.
        if (error.fields.board_token) setFieldError(error.fields.board_token);
        else if (error.code === "board_not_found") setFieldError(error.message);
      },
    });
  };

  const errorAtField = fieldError !== null;
  return (
    <SourceCard
      title="Company boards on Greenhouse"
      testId="source-greenhouse"
      badges={
        <>
          <Badge
            className={badgeClasses.badge}
            data-tone="neutral"
            leftSection={<Icon icon={IconBuilding} size={16} />}
          >
            Company-specific coverage
          </Badge>
          <StatusBadge kind="origin" value={sources.data_origin} />
        </>
      }
    >
      <p className={classes.text}>
        Greenhouse hosts the careers pages of many companies. Each board you add is searched live,
        and it only ever contains <strong>that one company&apos;s jobs</strong>. {setup.coverage}
      </p>
      <form
        className={classes.boardForm}
        onSubmit={submit}
        noValidate
        aria-label="Add a company board"
      >
        <TextInput
          label="Greenhouse board token"
          description={`${setup.token_hint}${
            setup.fixture_boards.length > 0
              ? ` Offline mode only knows the sample ${
                  setup.fixture_boards.length === 1 ? "board" : "boards"
                }: ${setup.fixture_boards.join(", ")}.`
              : ""
          }`}
          name="board_token"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          value={token}
          onChange={(event) => {
            setToken(event.currentTarget.value);
            if (fieldError) setFieldError(null);
          }}
          error={fieldError}
          maxLength={64}
        />
        <Button type="submit" variant="default" loading={addBoard.isPending}>
          Add board
        </Button>
      </form>
      {addBoard.error && !errorAtField ? (
        <ErrorAlert error={addBoard.error} title="Couldn't add the board" hideFields />
      ) : null}
      <p className={classes.muted} role="status" data-testid="board-added">
        {added}
      </p>
      {boards.length > 0 ? (
        <ul className={classes.plainList} aria-label="Company boards">
          {boards.map((board) => (
            <BoardRow key={board.id} source={board} />
          ))}
        </ul>
      ) : (
        <p className={classes.muted}>No company board added yet.</p>
      )}
      <p className={classes.muted}>
        <ExternalLink href={setup.docs_url}>Greenhouse Job Board API documentation</ExternalLink>
      </p>
    </SourceCard>
  );
}

function PortalCard({
  source,
  link,
  linkBasis,
  linksLoaded,
}: {
  source: Source;
  link: PortalLink | undefined;
  /** The query the "continue" link was built from; null when there is no search yet. */
  linkBasis: string | null;
  /** The portal links arrived: a portal without one (Indeed) has no "continue" link. */
  linksLoaded: boolean;
}) {
  const { setAlerts } = useSourceMutations();
  const portal = isPortal(source.id) ? source.id : null;
  const optedIn = setAlerts.isPending ? setAlerts.variables.enabled : Boolean(source.alerts_opt_in);
  const count = source.alert_listing_count ?? 0;

  return (
    <SourceCard
      title={source.name}
      testId={`source-${source.id}`}
      badges={
        <>
          <AccessBadge source={source} />
          <Badge className={badgeClasses.badge} data-tone="neutral" data-testid="no-live-search">
            No integrated live search
          </Badge>
        </>
      }
    >
      {source.access_verified ? null : (
        <p className={classes.notice} data-tone="amber" data-testid="access-unverified">
          <strong>{source.name}&apos;s access terms could not be verified.</strong> What follows is
          a cautious assumption, not a confirmed fact.
        </p>
      )}
      <p className={classes.text}>
        This app does not search {source.name}: no search interface is available to it, and it does
        not scrape.{" "}
        {source.missing_credentials
          ? `A live search would need: ${source.missing_credentials}`
          : ""}
      </p>
      <SourceFacts source={source} />

      <Title order={4} size="h5" className={classes.heading}>
        What you can do instead
      </Title>
      <Switch
        label={`Import ${source.name} job-alert emails`}
        description={`Off unless you switch it on, separately for each portal. Only ${source.name}'s alert emails are read, and only title, company, place and link are kept.`}
        checked={optedIn}
        onChange={(event) => {
          if (portal) setAlerts.mutate({ portal, enabled: event.currentTarget.checked });
        }}
        disabled={setAlerts.isPending || portal === null}
      />
      <ErrorAlert
        error={setAlerts.error}
        title={`Couldn't change the ${source.name} alert import`}
      />
      <div className={classes.stack} data-testid="alert-guide">
        <p className={classes.text}>
          <strong>Get these alerts every day:</strong>
        </p>
        <ol className={classes.bulletList}>
          <li>Search for your role on {source.name} and save the search as a job alert.</li>
          <li>
            Choose daily emails, sent to the Gmail address you connect here.
            {source.alert_settings_path ? ` Manage them under ${source.alert_settings_path}.` : ""}
          </li>
          <li>Switch the import on above. New alerts are read when Gmail syncs.</li>
        </ol>
        {source.alert_settings_url ? (
          <p className={classes.text}>
            <ExternalLink href={source.alert_settings_url}>
              Open {source.name}&apos;s alert settings
            </ExternalLink>
          </p>
        ) : null}
      </div>
      <p className={classes.text}>
        <Icon icon={IconMail} size={16} /> The emails come from your mailbox, so this needs Gmail
        connected.{" "}
        <Link className={classes.link} href="/gmail">
          Connect or check Gmail
        </Link>
        .{" "}
        {source.alert_help_url ? (
          <ExternalLink href={source.alert_help_url}>
            How job alerts work on {source.name}
          </ExternalLink>
        ) : null}
      </p>
      <p className={classes.muted} data-testid="alert-state">
        {source.alerts_opt_in
          ? `Alert import is on${
              source.alerts_opt_in_at ? ` since ${formatDateTime(source.alerts_opt_in_at)}` : ""
            }. `
          : "Alert import is off. "}
        {countLabel(count, "listing")} imported from {source.name} so far.{" "}
        {source.last_alert_at
          ? `Last alert email: ${formatDateTime(source.last_alert_at)}. `
          : "No alert email imported yet. "}
        {count > 0 ? (
          <Link className={classes.link} href={`/jobs?view=saved&provider=${source.id}`}>
            See the {source.name} listings
          </Link>
        ) : null}
      </p>

      <div className={classes.navLink} data-testid="portal-link">
        {link ? (
          <>
            <p>
              <ExternalLink href={link.url}>Continue searching on {source.name}</ExternalLink>
            </p>
            <p className={classes.muted}>
              A link for you to open, not a search result. {link.note}{" "}
              {linkBasis
                ? `Built from your latest search: ${linkBasis}.`
                : "You have no search yet, so it opens the portal's general job search."}
            </p>
          </>
        ) : linksLoaded ? (
          <p className={classes.muted}>
            {source.name} has no link here to continue your search: open {source.name} yourself.
          </p>
        ) : (
          <p className={classes.muted}>
            The link to continue on {source.name} is not available right now.
          </p>
        )}
      </div>
    </SourceCard>
  );
}

function FixtureImport({ onImported }: { onImported?: (result: AlertFixtureImport) => void }) {
  const { importFixtures } = useSourceMutations();
  const result = importFixtures.data ?? null;
  const needOptIn = result
    ? [
        ...new Set(
          result.results
            .filter((r) => r.status === "opt_in_required")
            .map((r) => portalName(r.portal)),
        ),
      ]
    : [];
  const nothingNew = result !== null && result.created === 0 && result.updated === 0;

  return (
    <section
      className={classes.panel}
      data-testid="fixture-import"
      aria-label="Sample alert emails"
    >
      <div className={classes.panelHeader}>
        <Title order={2} size="h3" className={classes.heading}>
          Sample alert emails
        </Title>
        <StatusBadge kind="origin" value="fixture" />
      </div>
      <p className={classes.text}>
        This server runs in offline mode. Instead of a mailbox it can import invented LinkedIn,
        Stepstone, XING and Indeed alert emails, for the portals whose alert import is switched on
        above. The listings are labelled “Imported alert” and “Fixture data”.
      </p>
      <div>
        <Button
          variant="default"
          onClick={() => importFixtures.mutate(undefined, { onSuccess: onImported })}
          loading={importFixtures.isPending}
        >
          Import sample alert emails (fixture data)
        </Button>
      </div>
      <ErrorAlert error={importFixtures.error} title="Couldn't import the sample emails" />
      <div role="status" data-testid="fixture-import-result">
        {result ? (
          <p className={classes.text}>
            <strong>
              {nothingNew
                ? "Nothing new was added."
                : `${countLabel(result.created, "new listing")}, ${result.updated} updated.`}
            </strong>{" "}
            {needOptIn.length > 0
              ? `Switch on alert import for ${needOptIn.join(", ")} above to import those emails. `
              : null}
            {nothingNew && needOptIn.length === 0
              ? "Every sample email was imported before; importing twice adds nothing. "
              : null}
            <Link className={classes.link} href="/jobs?view=saved&source_kind=imported_alert">
              See the imported listings
            </Link>
          </p>
        ) : null}
      </div>
      {result ? (
        <div className={classes.tableWrap}>
          <Table withTableBorder data-testid="fixture-import-table">
            <Table.Thead>
              <Table.Tr>
                <Table.Th scope="col">Portal</Table.Th>
                <Table.Th scope="col">Email subject</Table.Th>
                <Table.Th scope="col">Result</Table.Th>
                <Table.Th scope="col">New</Table.Th>
                <Table.Th scope="col">Updated</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {result.results.map((row) => (
                <Table.Tr key={row.message_id} data-portal={row.portal} data-status={row.status}>
                  <Table.Td>{portalName(row.portal)}</Table.Td>
                  <Table.Td lang={row.language}>{row.subject}</Table.Td>
                  <Table.Td>{alertResultLabel(row.status)}</Table.Td>
                  <Table.Td>{row.created}</Table.Td>
                  <Table.Td>{row.updated}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </div>
      ) : null}
    </section>
  );
}

export function SourcesView() {
  const sources = useSources();
  const authStatus = useAuthStatus();
  const gmail = useGmailStatus();
  const searches = useSearches();
  // The "continue on the portal" links are built for the criteria of the latest search.
  const latest = searches.data?.[0] ?? null;
  const criteria = latest?.criteria ?? NO_CRITERIA;
  const portalLinks = usePortalLinks(criteria, !searches.isLoading);
  const linkBasis = latest && !isEmptyCriteria(latest.criteria) ? latest.query : null;

  if (sources.isLoading) {
    return (
      <div className={classes.stack} role="status" aria-label="Loading sources">
        <Skeleton height={180} />
        <Skeleton height={180} />
        <Skeleton height={180} />
      </div>
    );
  }
  if (!sources.data) {
    return (
      <ErrorAlert
        error={sources.error}
        title="Couldn't load the sources"
        onRetry={() => void sources.refetch()}
        retrying={sources.isFetching}
      />
    );
  }

  const data = sources.data;
  const arbeitnow = data.sources.find((source) => source.source === "arbeitnow");
  const adzuna = data.sources.find((source) => source.source === "adzuna");
  const arbeitsagentur = data.sources.find((source) => source.source === "arbeitsagentur");
  const portals = data.sources.filter((source) => source.integration === "alert_import");
  // Offline mode as the server reports it for sign-in; the import endpoint refuses otherwise.
  const offline = authStatus.data?.offline_mode === true;

  return (
    <div className={classes.stack}>
      {data.data_origin === "fixture" ? (
        <p className={classes.notice} data-tone="amber" data-testid="offline-sources-note">
          <strong>Offline mode.</strong> The live sources answer with built-in sample feeds; their
          results are labelled “Fixture data”.
        </p>
      ) : null}

      <section className={classes.stack} aria-labelledby="live-sources-heading">
        <div>
          <Title order={2} size="h3" id="live-sources-heading" className={classes.heading}>
            Live search sources
          </Title>
          <p className={classes.muted}>
            Searched when you run a search on Find jobs, and each day for the saved searches you
            check daily. None of them needs Gmail.
          </p>
        </div>
        <div className={classes.sourceCards}>
          {arbeitnow ? <ArbeitnowCard source={arbeitnow} /> : null}
          {adzuna ? <AdzunaCard source={adzuna} /> : null}
          {arbeitsagentur ? <ArbeitsagenturCard source={arbeitsagentur} /> : null}
          <GreenhouseCard sources={data} />
        </div>
      </section>

      <section className={classes.stack} aria-labelledby="portal-sources-heading">
        <div>
          <Title order={2} size="h3" id="portal-sources-heading" className={classes.heading}>
            Daily alerts from job portals
          </Title>
          <p className={classes.text}>
            LinkedIn, Stepstone, XING and Indeed offer this app no way to search jobs, so they are{" "}
            <strong>not</strong> part of the live search. Each can email you new jobs every day:
            switch on the import for a portal and its alert emails become listings here. The email
            itself is not stored.
          </p>
        </div>
        {gmail.data && !gmail.data.connected ? (
          <p className={classes.notice} data-tone="amber" data-testid="gmail-not-connected">
            <strong>Gmail is not connected.</strong> Alert emails are read from your mailbox, so
            nothing is imported until you connect it.{" "}
            <Link className={classes.link} href="/gmail">
              Set up Gmail in Inbox
            </Link>
          </p>
        ) : null}
        <ErrorAlert
          error={portalLinks.error}
          title="Couldn't build the links to the portals"
          onRetry={() => void portalLinks.refetch()}
          retrying={portalLinks.isFetching}
        />
        <div className={classes.sourceCards}>
          {portals.map((source) => (
            <PortalCard
              key={source.id}
              source={source}
              link={portalLinks.data?.find((link) => link.portal === source.id)}
              linkBasis={linkBasis}
              linksLoaded={portalLinks.isSuccess}
            />
          ))}
        </div>
      </section>

      {offline ? <FixtureImport /> : null}
    </div>
  );
}
