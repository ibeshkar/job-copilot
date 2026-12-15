// What: the "Search" view of Find jobs — the search bar and its filter menus, the running
//       search, a short line about where the results come from (with the full search details
//       one click away), and the results beside the open role.
// Why: a search is a background run on the server. This view
//      - starts one per click (an Idempotency-Key per click, `useStartRun`),
//      - follows it (`useTrackedRun`; a refresh during a search shows the same run again),
//      - and afterwards reads the stored result (`GET /discovery/searches/{id}`), all of it, so
//        "N jobs", the sort and the source filter describe the whole result.
//      The search on screen is in the address (`?search=ID`), the open role too (`?listing=ID`);
//      opening the page again shows the latest search. Nothing is ever started on mount.
//      A saved search marks the jobs the user hadn't seen as "New" (a chip, a badge per card, a
//      banner); `?new=1` lists only those. Opening a saved search tells the server it was looked
//      at, so the same jobs are not "New" next time (their badges stay for this visit).
// Used by: src/app/(app)/jobs/JobsView.tsx.

"use client";

import { Button, CloseButton, Skeleton } from "@mantine/core";
import { IconChevronDown, IconChevronUp } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { EmptyState, ErrorAlert, Icon, LinkButton, RunProgress, SortMenu } from "@/components";
import { runStorageKey, useStartRun, useTrackedRun } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { useStoredValue, writeStored } from "@/lib/browser-storage";

import {
  discoveryKeys,
  fetchExampleSearch,
  MAX_PAGE_SIZE,
  SEARCH_RUN_SUBJECT,
  startSearch,
  useDailyMutations,
  useSearches,
  useSearchResults,
} from "./api";
import {
  apiFieldErrors,
  criteriaToForm,
  EMPTY_FORM,
  formToCriteria,
  parseStoredForm,
  validateForm,
  type SearchFormErrors,
  type SearchFormValues,
} from "./criteria";
import classes from "./discovery.module.css";
import { countLabel, formatDate, formatDateTime, newJobsLabel, providerName } from "./labels";
import { ListingsSplit, parseListingParam, type SplitItem } from "./ListingsSplit";
import results from "./results.module.css";
import { SearchBar, type SourceChoice } from "./SearchBar";
import { ResultOriginBadge, SearchSummary } from "./SearchSummary";
import { useNow } from "./useNow";
import type { ExampleSearch, SearchCriteria, SearchPage, SearchResult } from "./types";

/**
 * Where the form of the running search is kept for this browser tab, so that a refresh during
 * a search shows what is being searched for. It shares the run ids' prefix: signing out
 * removes it with them.
 */
const FORM_STORAGE_KEY = runStorageKey(`${SEARCH_RUN_SUBJECT}:form`);

export type ResultSort = "best" | "newest";

const SORTS = [
  { value: "best", label: "Best match" },
  { value: "newest", label: "Newest" },
] as const;

function time(iso: string | null | undefined): number {
  const value = iso ? Date.parse(iso) : Number.NaN;
  return Number.isNaN(value) ? 0 : value;
}

/** The results in the chosen order: the server's (best match first) or newest first. */
export function sortResults(items: readonly SearchResult[], sort: ResultSort): SearchResult[] {
  if (sort === "best") return [...items];
  return [...items].sort(
    (a, b) =>
      time(b.listing.posted_at ?? b.listing.first_seen_at) -
      time(a.listing.posted_at ?? a.listing.first_seen_at),
  );
}

/** Each provider among the results with how many results it has, most first. */
export function sourceChoices(items: readonly SearchResult[]): SourceChoice[] {
  const counts = new Map<string, number>();
  for (const item of items) {
    counts.set(item.listing.provider, (counts.get(item.listing.provider) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([value, count]) => ({ value, label: providerName(value), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

function parseSearchParam(value: string | null): number | null {
  return parseListingParam(value);
}

/** "since yesterday", "since 28 Nov 2026" or "since your last visit". */
export function sinceLabel(lastViewed: string | null | undefined, nowMs: number): string {
  if (!lastViewed) return "since your last visit";
  const day = (ms: number): string => new Date(ms).toDateString();
  const viewed = Date.parse(lastViewed);
  if (Number.isNaN(viewed)) return "since your last visit";
  if (day(viewed) === day(nowMs)) return "since your last visit";
  if (day(viewed) === day(nowMs - 24 * 3600 * 1000)) return "since yesterday";
  return `since ${formatDate(lastViewed)}`;
}

/** The banner over a saved search's results when some are new. */
function NewBanner({
  count,
  since,
  onShow,
  onDismiss,
  showing,
}: {
  count: number;
  since: string;
  onShow: () => void;
  onDismiss: () => void;
  showing: boolean;
}) {
  return (
    <div className={results.newBanner} role="status" data-testid="new-banner">
      <p className={results.newBannerText}>
        {newJobsLabel(count)} {since}
      </p>
      {showing ? null : (
        <Button variant="subtle" size="compact-sm" onClick={onShow}>
          Show them
        </Button>
      )}
      <CloseButton aria-label="Dismiss the new jobs message" onClick={onDismiss} />
    </div>
  );
}

/** The criteria without empty fields, keys sorted: what the form can express. */
function comparable(criteria: SearchCriteria): string {
  const entries = Object.entries(criteria)
    .filter(([, value]) => value !== null && value !== undefined)
    .sort(([a], [b]) => a.localeCompare(b));
  return JSON.stringify(entries);
}

/**
 * Whether two searches ask for the same thing. A field the form doesn't have (P9's
 * `radius_km`, null unless set through the API) must not count as a change.
 */
export function sameCriteria(a: SearchCriteria, b: SearchCriteria): boolean {
  return comparable(a) === comparable(b);
}

function ResultsSkeleton() {
  return (
    <div className={results.resultList} role="status" aria-label="Loading results">
      {[0, 1, 2].map((index) => (
        <div key={index} className={results.resultCard}>
          <Skeleton height={40} width={40} />
          <div className={results.resultText}>
            <Skeleton height={20} width="70%" />
            <Skeleton height={14} width="40%" mt={6} />
            <Skeleton height={14} width="55%" mt={6} />
          </div>
        </div>
      ))}
    </div>
  );
}

/** One line about the results' origin and sources; the full search details fold out. */
function SearchDetails({
  page,
  onRetry,
  retrying,
}: {
  page: SearchPage;
  onRetry: () => void;
  retrying: boolean;
}) {
  // A source that failed is worth seeing at once.
  const [opened, setOpened] = useState(page.partial);
  const live = page.sources.filter((source) => source.source !== "saved");
  return (
    <div className={`${classes.stack} ${results.details}`}>
      <div className={classes.inline} data-testid="search-status">
        <span data-testid="result-origin-short" data-origin={page.data_origin}>
          <ResultOriginBadge origin={page.data_origin} />
        </span>
        <span className={classes.muted}>
          {page.data_origin === "fixture" ? "Built-in sample feeds, not live sources. " : null}
          {countLabel(live.length, "source")} searched {formatDateTime(page.ran_at)}
          {page.partial ? " · some did not deliver complete data" : ""}
        </span>
        <Button
          variant="subtle"
          size="compact-sm"
          onClick={() => setOpened((value) => !value)}
          aria-expanded={opened}
          rightSection={<Icon icon={opened ? IconChevronUp : IconChevronDown} size={16} />}
        >
          {opened ? "Hide search details" : "Search details"}
        </Button>
      </div>
      {opened ? (
        // On a wide screen the details scroll in a bounded box, so the results keep their room.
        <div className={results.detailsBody}>
          <SearchSummary page={page} onRetry={onRetry} retrying={retrying} />
        </div>
      ) : null}
    </div>
  );
}

export function SearchView() {
  const queryClient = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const roleRef = useRef<HTMLInputElement>(null);

  // What the user typed, for the search it was typed over: opening another search (Saved
  // searches) shows that search's criteria instead.
  const [draft, setDraft] = useState<{ searchId: number | null; values: SearchFormValues } | null>(
    null,
  );
  const [clientErrors, setClientErrors] = useState<SearchFormErrors>({});
  const [sort, setSort] = useState<ResultSort>("best");
  const [hidden, setHidden] = useState<{ searchId: number | null; providers: string[] }>({
    searchId: null,
    providers: [],
  });

  const searches = useSearches();
  const tracked = useTrackedRun<SearchPage>(SEARCH_RUN_SUBJECT);
  const { markViewed } = useDailyMutations();
  const nowMs = useNow(60_000);
  const viewedHere = useRef(new Set<number>());
  const [dismissed, setDismissed] = useState<number | null>(null);

  // The search this tab last ran to the end. A fixture search can finish before the first
  // poll, so this is read from the run's state, not from a "just finished" event. The run's
  // result is only used for its search id: the cards come from the server, which knows what
  // has happened to each listing since (saved, applied).
  const finishedRunId = tracked.run?.status === "succeeded" ? tracked.run.id : null;
  const finishedSearchId =
    tracked.run?.status === "succeeded" ? (tracked.run.result?.search_id ?? null) : null;
  const handledRun = useRef<string | null>(null);
  // Runs started from this page. Only those replace the search in the address: a run that
  // finished before the page was opened must not, or a reload of `?search=…` would jump.
  const startedHere = useRef(new Set<string>());
  /** The criteria of the last search started here, as JSON. */
  const submitted = useRef<string | null>(null);
  /** A criteria menu closed while a search ran: search again once it has finished. */
  const pendingRerun = useRef(false);

  const starter = useStartRun<SearchCriteria, SearchPage>({
    start: (criteria, context) => startSearch(criteria, MAX_PAGE_SIZE, context.headers),
    onStarted: (started) => {
      startedHere.current.add(started.id);
      tracked.track(started);
    },
  });

  useEffect(() => {
    if (finishedRunId === null || handledRun.current === finishedRunId) return;
    handledRun.current = finishedRunId;
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.searches });
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.listings });
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.sources });
    if (!startedHere.current.has(finishedRunId) || finishedSearchId === null) return;
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.searchResults(finishedSearchId) });
    // Criteria changed while this search ran stay in the bar, now over the new search; a
    // menu closed meanwhile searches again with them.
    const carried =
      draft !== null && JSON.stringify(formToCriteria(draft.values)) !== submitted.current
        ? draft.values
        : null;
    setDraft(carried === null ? null : { searchId: finishedSearchId, values: carried });
    if (carried !== null && pendingRerun.current) {
      pendingRerun.current = false;
      if (Object.keys(validateForm(carried)).length === 0) {
        const criteria = formToCriteria(carried);
        submitted.current = JSON.stringify(criteria);
        writeStored("session", FORM_STORAGE_KEY, JSON.stringify(carried));
        starter.start(criteria);
      }
    }
    const next = new URLSearchParams(params.toString());
    next.set("search", String(finishedSearchId));
    next.delete("listing");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  }, [finishedRunId, finishedSearchId, queryClient, params, pathname, router, draft, starter]);

  const example = useMutation<ExampleSearch, ApiError, void>({
    mutationFn: fetchExampleSearch,
    onSuccess: (answer) => {
      setEdited(criteriaToForm(answer.criteria));
      setClientErrors({});
      roleRef.current?.focus();
    },
  });

  // Which search is on screen: the one in the address, else the one this tab just ran, else
  // the latest the server knows.
  const latestId = searches.data?.[0]?.id ?? null;
  const searchId = parseSearchParam(params.get("search")) ?? finishedSearchId ?? latestId;
  const answer = useSearchResults(searchId);
  const shown = answer.data && answer.data.search_id === searchId ? answer.data : null;
  const summary = searches.data?.find((search) => search.id === searchId) ?? null;
  const saved = summary?.pinned ?? false;
  const newOnly = saved && params.get("new") === "1";

  // Opening a saved search: the server notes it, so these jobs aren't "New" next time. The
  // results on screen keep their badges (they were read before).
  const shownId = shown?.search_id ?? null;
  useEffect(() => {
    if (shownId === null || !saved || viewedHere.current.has(shownId)) return;
    viewedHere.current.add(shownId);
    markViewed.mutate(shownId);
  }, [shownId, saved, markViewed]);

  const setNewOnly = (value: boolean): void => {
    const next = new URLSearchParams(params.toString());
    if (value) next.set("new", "1");
    else next.delete("new");
    next.delete("listing");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  const storedForm = useStoredValue("session", FORM_STORAGE_KEY);
  const shownCriteria =
    shown?.criteria ?? searches.data?.find((search) => search.id === searchId)?.criteria ?? null;
  const baseForm = useMemo<SearchFormValues>(() => {
    // A search is running (also after a refresh): show what it is searching for.
    if (tracked.isActive) {
      const running = parseStoredForm(storedForm);
      if (running) return running;
    }
    return shownCriteria ? criteriaToForm(shownCriteria) : EMPTY_FORM;
  }, [tracked.isActive, storedForm, shownCriteria]);
  const edited = draft !== null && draft.searchId === searchId ? draft.values : null;
  const values = edited ?? baseForm;
  const setEdited = (next: SearchFormValues | null): void =>
    setDraft(next === null ? null : { searchId, values: next });

  const serverErrors = starter.error ? apiFieldErrors(starter.error.fields) : null;
  const errors: SearchFormErrors = { ...(serverErrors?.errors ?? {}), ...clientErrors };
  const busy = starter.isStarting || tracked.isActive;

  const run = (criteria: SearchCriteria, form: SearchFormValues): void => {
    submitted.current = JSON.stringify(criteria);
    writeStored("session", FORM_STORAGE_KEY, JSON.stringify(form));
    starter.start(criteria);
  };

  const submit = (): void => {
    const problems = validateForm(values);
    setClientErrors(problems);
    if (Object.keys(problems).length > 0 || busy) return;
    run(formToCriteria(values), values);
  };

  /** A criteria menu closed: search again only when the criteria of the search shown changed. */
  const filtersClosed = (): void => {
    if (edited === null) return;
    if (busy) {
      pendingRerun.current = true;
      return;
    }
    const criteria = formToCriteria(edited);
    // Before the first search the menus only fill the form: "Search" starts it.
    if (!shownCriteria || sameCriteria(criteria, shownCriteria)) return;
    submit();
  };

  /** The same search again: how a source that failed or was rate limited is retried. */
  const searchAgain = (): void => {
    if (busy || !shown) return;
    setEdited(null);
    run(shown.criteria, criteriaToForm(shown.criteria));
  };

  const useExample = (): void => {
    starter.reset();
    example.mutate();
  };

  const noSearchYet = searches.isSuccess && searches.data.length === 0 && searchId === null;
  const runFailed = tracked.run?.status === "failed" || tracked.run?.status === "interrupted";

  const hiddenProviders = hidden.searchId === searchId ? hidden.providers : [];
  const allResults = shown?.results ?? [];
  const sources = sourceChoices(allResults);
  const newCount = allResults.filter((result) => result.is_new).length;
  const items: SplitItem[] = sortResults(allResults, sort)
    .filter((result) => !hiddenProviders.includes(result.listing.provider))
    .filter((result) => !newOnly || result.is_new)
    .map((result) => ({
      listing: result.listing,
      match: { matched: result.matched, unknown: result.unknown },
      isNew: saved && result.is_new,
    }));

  return (
    <div className={classes.stack} data-current-search={searchId ?? undefined} data-fill>
      <SearchBar
        values={values}
        errors={errors}
        onChange={(next) => {
          setEdited(next);
          if (Object.keys(clientErrors).length > 0) setClientErrors({});
        }}
        onSubmit={submit}
        onFiltersClosed={filtersClosed}
        onUseExample={useExample}
        onClear={() => {
          setEdited(EMPTY_FORM);
          setClientErrors({});
          starter.reset();
          roleRef.current?.focus();
        }}
        exampleLoading={example.isPending}
        starting={starter.isStarting}
        searching={tracked.isActive}
        roleRef={roleRef}
        sources={sources}
        hiddenSources={hiddenProviders}
        onHiddenSourcesChange={(providers) => setHidden({ searchId, providers })}
        newCount={saved && shown ? newCount : null}
        newOnly={newOnly}
        onNewOnlyChange={setNewOnly}
      />
      <ErrorAlert
        error={example.error}
        title="Couldn't load the example"
        onRetry={useExample}
        retrying={example.isPending}
      />
      <ErrorAlert
        error={starter.error}
        title="Couldn't start the search"
        onRetry={submit}
        retrying={starter.isStarting}
        hideFields={serverErrors !== null && Object.keys(serverErrors.other).length === 0}
      />

      <RunProgress
        run={tracked.run}
        title="Searching job sources"
        pollError={tracked.pollError}
        onRetry={submit}
        retrying={starter.isStarting}
        retryLabel="Search again"
        hideWhenSucceeded
      >
        {runFailed ? (
          <div>
            <Button variant="subtle" size="xs" onClick={tracked.clear}>
              Dismiss
            </Button>
          </div>
        ) : null}
      </RunProgress>

      {searches.isLoading ? <ResultsSkeleton /> : null}
      <ErrorAlert
        error={searches.error}
        title="Couldn't load your searches"
        onRetry={() => void searches.refetch()}
        retrying={searches.isFetching}
      />

      {noSearchYet && !busy ? (
        <EmptyState
          title="No search yet"
          description="Enter a role and a place above and choose “Search”. Results from your enabled sources appear here, each labelled with where it came from. To see how it works, fill in the example: Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack Compose."
          action={
            <Button variant="default" onClick={useExample} loading={example.isPending}>
              Use the example search
            </Button>
          }
          secondaryAction={
            <LinkButton href="/jobs/sources" variant="subtle">
              Check the sources first
            </LinkButton>
          }
        />
      ) : null}

      {searchId !== null && answer.isLoading ? <ResultsSkeleton /> : null}
      {searchId !== null ? (
        <ErrorAlert
          error={answer.error}
          title="Couldn't load the results"
          onRetry={() => void answer.refetch()}
          retrying={answer.isFetching}
        />
      ) : null}

      {shown ? (
        <>
          <SearchDetails key={shown.search_id} page={shown} onRetry={searchAgain} retrying={busy} />
          {saved && newCount > 0 && dismissed !== shown.search_id ? (
            <NewBanner
              count={newCount}
              since={sinceLabel(shown.last_viewed_at, nowMs)}
              showing={newOnly}
              onShow={() => setNewOnly(true)}
              onDismiss={() => setDismissed(shown.search_id)}
            />
          ) : null}
          <ListingsSplit
            listLabel="Search results"
            items={items}
            head={
              <>
                <h2 className={results.listTitle} role="status" data-testid="result-count">
                  {countLabel(shown.total, "job")}
                  {hiddenProviders.length > 0 || newOnly ? ` · ${items.length} shown` : ""}
                  {answer.isPlaceholderData ? " · loading…" : ""}
                </h2>
                <SortMenu
                  options={SORTS}
                  value={sort}
                  onChange={setSort}
                  label="Sort results"
                  showValue
                />
              </>
            }
            empty={
              <div className={classes.panel} data-testid="no-results">
                <h3 className={classes.heading}>
                  {shown.total === 0
                    ? "Nothing matched this search"
                    : newOnly
                      ? "No new jobs in this search"
                      : "No results from these sources"}
                </h3>
                {newOnly && shown.total > 0 ? (
                  <Button variant="default" onClick={() => setNewOnly(false)}>
                    Show all results
                  </Button>
                ) : shown.total === 0 ? (
                  <ul className={classes.bulletList}>
                    <li>Every word of the role must be in the job title: try fewer words.</li>
                    <li>Remove a filter such as language, posting date or work mode.</li>
                    <li>
                      The sources only hold their newest listings.{" "}
                      <Link href="/jobs/sources">Add a company board or check your sources</Link>.
                    </li>
                  </ul>
                ) : (
                  <Button variant="default" onClick={() => setHidden({ searchId, providers: [] })}>
                    Show all sources
                  </Button>
                )}
              </div>
            }
          />
        </>
      ) : null}
    </div>
  );
}

export { SORTS as RESULT_SORTS };
