// What: the summary that always sits above the search results — the query as the server read
//       it, whether the data is live or fixture, and for every source: how its fetch went,
//       when it last succeeded, what it covers, which filters it could not apply, how to
//       credit it, and its error with a way to retry.
// Why: results from job sources are only trustworthy with their context. A source that failed
//      or was rate limited is named with its own message (the other sources' results stay),
//      and links to LinkedIn, Stepstone and XING are shown as navigation, not as results.
// Used by: SearchView.tsx.

"use client";

import { Badge, Button, Title } from "@mantine/core";
import { IconAlertTriangle, IconCheck, IconClock } from "@tabler/icons-react";
import Link from "next/link";
import { useId } from "react";

import { ExternalLink, StatusBadge, UntrustedText } from "@/components";
import badgeClasses from "@/components/StatusBadge.module.css";

import classes from "./discovery.module.css";
import {
  countLabel,
  formatDateTime,
  retryWait,
  seniorityLabel,
  sourceStatusLabel,
  type DateOptions,
} from "./labels";
import type { SearchPage, SourceStatus } from "./types";
import { useNow } from "./useNow";

/** "Live" or "Fixture data" for a whole result set; both badges when it is mixed. */
export function ResultOriginBadge({ origin }: { origin: SearchPage["data_origin"] }) {
  switch (origin) {
    case "live":
      return <StatusBadge kind="origin" value="live" />;
    case "fixture":
      return <StatusBadge kind="origin" value="fixture" />;
    case "mixed":
      return (
        <span className={classes.inline} data-testid="origin-mixed">
          <StatusBadge kind="origin" value="live" />
          <StatusBadge kind="origin" value="fixture" />
        </span>
      );
    case "none":
      return <span className={classes.muted}>No data</span>;
  }
}

function TimeValue({ iso, timeZone }: { iso: string | null | undefined } & DateOptions) {
  const text = formatDateTime(iso, { timeZone });
  if (!iso || !text) return null;
  return <time dateTime={iso}>{text}</time>;
}

interface SourceRowProps extends DateOptions {
  source: SourceStatus;
  now: number;
  onRetry?: () => void;
  retrying: boolean;
}

function SourceRow({ source, now, onRetry, retrying, timeZone }: SourceRowProps) {
  const status = sourceStatusLabel(source.status);
  const isStored = source.source === "saved";
  const error = source.error ?? null;
  const wait = error ? retryWait(error.retry_at ?? source.backoff_until, now, { timeZone }) : null;
  const icon =
    source.status === "ok" ? (
      <IconCheck size={12} aria-hidden="true" />
    ) : source.status === "rate_limited" ? (
      <IconClock size={12} aria-hidden="true" />
    ) : (
      <IconAlertTriangle size={12} aria-hidden="true" />
    );

  return (
    <li
      className={classes.source}
      data-testid="source-status"
      data-source-id={source.source_id}
      data-status={source.status}
      data-problem={status.problem}
    >
      <p className={classes.sourceName}>{source.name}</p>
      <div className={classes.inline}>
        <Badge className={badgeClasses.badge} leftSection={icon} data-tone={status.tone}>
          {isStored ? "Checked" : status.label}
        </Badge>
        {source.data_origin ? <StatusBadge kind="origin" value={source.data_origin} /> : null}
        {source.from_cache ? <span className={classes.muted}>from the cache</span> : null}
      </div>

      {isStored ? (
        <p className={classes.text}>
          {source.matched_count} of {countLabel(source.fetched_count, "stored listing")} matched.
        </p>
      ) : (
        <>
          <p className={classes.text}>
            Last successful fetch:{" "}
            {source.last_success_at ? (
              <TimeValue iso={source.last_success_at} timeZone={timeZone} />
            ) : (
              <span className={classes.missing}>none yet</span>
            )}
            {source.fetched_at && source.fetched_at !== source.last_success_at ? (
              <>
                {" "}
                (data shown is from <TimeValue iso={source.fetched_at} timeZone={timeZone} />)
              </>
            ) : null}
          </p>
          <p className={classes.text}>
            {source.matched_count} of {countLabel(source.fetched_count, "listing")} matched.
          </p>
        </>
      )}

      {error ? (
        <div
          className={classes.sourceError}
          role="group"
          aria-label={`Problem with ${source.name}`}
        >
          <p>
            <strong>{error.message}</strong>
          </p>
          {error.retryable ? (
            <>
              <p data-testid="retry-info">
                {wait
                  ? `This source asked for a pause. It can be retried ${wait}.`
                  : "It can be retried now."}
              </p>
              {onRetry ? (
                <Button
                  variant="default"
                  size="xs"
                  onClick={onRetry}
                  loading={retrying}
                  disabled={wait !== null}
                  aria-label={`Search again to retry ${source.name}`}
                >
                  Search again
                </Button>
              ) : null}
            </>
          ) : (
            <p>
              Searching again will not help.{" "}
              <Link className={classes.link} href="/jobs/sources">
                Check this source in the source setup
              </Link>
              .
            </p>
          )}
        </div>
      ) : source.message ? (
        <p className={classes.muted}>{source.message}</p>
      ) : null}

      <p className={classes.muted}>
        {source.source === "greenhouse" ? <strong>Company-specific coverage. </strong> : null}
        {source.coverage}
      </p>

      {source.filter_gaps && source.filter_gaps.length > 0 ? (
        <div data-testid="filter-gaps">
          <p className={classes.text}>Filters this source could not fully apply:</p>
          <ul className={classes.bulletList}>
            {source.filter_gaps.map((gap) => (
              <li key={gap}>{gap}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {source.attribution ? (
        <p className={classes.muted} data-testid="attribution">
          {source.attribution.text}{" "}
          <ExternalLink href={source.attribution.url}>{source.attribution.name}</ExternalLink>
        </p>
      ) : null}
    </li>
  );
}

export interface SearchSummaryProps extends DateOptions {
  page: SearchPage;
  /** Runs the same search again (the way to retry a source that failed). */
  onRetry?: () => void;
  /** True while a search is starting or running. */
  retrying?: boolean;
}

export function SearchSummary({ page, onRetry, retrying = false, timeZone }: SearchSummaryProps) {
  const headingId = useId();
  const now = useNow();
  const live = page.sources.filter((source) => source.source !== "saved");
  const troubled = live.filter((source) => sourceStatusLabel(source.status).problem);
  const level = seniorityLabel(page.interpreted.seniority);

  return (
    <section className={classes.panel} aria-labelledby={headingId} data-testid="search-summary">
      <div className={classes.panelHeader}>
        <Title order={2} size="h4" id={headingId} className={classes.heading}>
          Search summary
        </Title>
        <span data-testid="result-origin" data-origin={page.data_origin}>
          <ResultOriginBadge origin={page.data_origin} />
        </span>
      </div>

      <div>
        <UntrustedText text={page.query} className={classes.query} preserveLineBreaks={false} />
        <p className={classes.muted}>
          {page.interpreted.role_terms.length > 0 ? (
            <>Title words searched for: {page.interpreted.role_terms.join(", ")}. </>
          ) : null}
          {level ? <>Level read from the role: {level}. </> : null}
          Searched <TimeValue iso={page.ran_at} timeZone={timeZone} />.
        </p>
      </div>

      {page.data_origin === "fixture" ? (
        <p className={classes.notice} data-tone="amber" data-testid="fixture-notice">
          <strong>Fixture data.</strong> These results come from built-in sample feeds, not from the
          live job sources.
        </p>
      ) : null}
      {page.data_origin === "mixed" ? (
        <p className={classes.notice} data-tone="amber" data-testid="fixture-notice">
          <strong>Live and fixture data.</strong> Some results are built-in samples; each card says
          which.
        </p>
      ) : null}

      {page.partial ? (
        <p className={classes.notice} data-tone="amber" role="status" data-testid="partial-notice">
          <strong>Partial results.</strong> {troubled.length} of {countLabel(live.length, "source")}{" "}
          did not deliver fresh, complete data: {troubled.map((source) => source.name).join(", ")}.
          The results below come from what the sources did deliver; each problem is shown beside its
          source.
        </p>
      ) : null}

      <Title order={3} size="h5" className={classes.heading}>
        Enabled sources ({live.length})
      </Title>
      {live.length === 0 ? (
        <p className={classes.notice} data-testid="no-sources">
          No live source was enabled for this search.{" "}
          <Link className={classes.link} href="/jobs/sources">
            Enable Arbeitnow or add a company board
          </Link>
          .
        </p>
      ) : null}
      <ul className={classes.sourceList}>
        {page.sources.map((source) => (
          <SourceRow
            key={source.source_id}
            source={source}
            now={now}
            onRetry={onRetry}
            retrying={retrying}
            timeZone={timeZone}
          />
        ))}
      </ul>

      {page.notes.length > 0 ? (
        <ul className={classes.bulletList} data-testid="search-notes">
          {page.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      {page.portal_links.length > 0 ? (
        <div className={classes.navLink} data-testid="portal-links">
          <p>
            <strong>Continue on a portal.</strong> These are links for you to open, not search
            results: this app does not search{" "}
            {page.portal_links.map((link) => link.name).join(", ")}.
          </p>
          <ul className={classes.inlineList}>
            {page.portal_links.map((link) => (
              <li key={link.portal}>
                <ExternalLink href={link.url}>Continue searching on {link.name}</ExternalLink>
              </li>
            ))}
          </ul>
          <p className={classes.muted}>
            {page.portal_links[0]?.note}{" "}
            <Link className={classes.link} href="/jobs/sources">
              Import their job-alert emails instead
            </Link>
            .
          </p>
        </div>
      ) : null}
    </section>
  );
}
