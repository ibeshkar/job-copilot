// What: the "Search" view of the Jobs page — the form, the running search, the summary and
//       the result cards with pagination.
// Why: a search is a background run on the server. This view
//      - starts one per click (an Idempotency-Key per click, `useStartRun`),
//      - follows it (`useTrackedRun`; a refresh during a search shows the same run again),
//      - and afterwards reads pages from the stored result (`GET /discovery/searches/{id}`).
//      Opening the page again shows the latest search from `GET /discovery/searches`; nothing
//      is ever started on mount.
// Used by: src/app/(app)/jobs/JobsView.tsx.

"use client";

import { Button, NativeSelect, Pagination, Skeleton, Title } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { EmptyState, ErrorAlert, LinkButton, RunProgress } from "@/components";
import { runStorageKey, useStartRun, useTrackedRun } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { useStoredValue, writeStored } from "@/lib/browser-storage";

import {
  DEFAULT_PAGE_SIZE,
  discoveryKeys,
  fetchExampleSearch,
  PAGE_SIZES,
  SEARCH_RUN_SUBJECT,
  startSearch,
  useSearches,
  useSearchPage,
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
import { countLabel, formatDateTime } from "./labels";
import { ListingCard } from "./ListingCard";
import { SearchForm } from "./SearchForm";
import { SearchSummary } from "./SearchSummary";
import type { ExampleSearch, SearchCriteria, SearchPage } from "./types";

/**
 * Where the form of the running search is kept for this browser tab, so that a refresh during
 * a search shows what is being searched for. It shares the run ids' prefix: signing out
 * removes it with them.
 */
const FORM_STORAGE_KEY = runStorageKey(`${SEARCH_RUN_SUBJECT}:form`);

function ResultsSkeleton() {
  return (
    <div className={classes.results} role="status" aria-label="Loading results">
      {[0, 1, 2].map((index) => (
        <div key={index} className={classes.card}>
          <Skeleton height={20} width="55%" />
          <Skeleton height={14} width="35%" />
          <Skeleton height={48} />
          <Skeleton height={30} width="70%" />
        </div>
      ))}
    </div>
  );
}

export function SearchView() {
  const queryClient = useQueryClient();
  const roleRef = useRef<HTMLInputElement>(null);
  const resultsRef = useRef<HTMLHeadingElement>(null);

  const [edited, setEdited] = useState<SearchFormValues | null>(null);
  const [clientErrors, setClientErrors] = useState<SearchFormErrors>({});
  const [selection, setSelection] = useState<{ searchId: number; page: number } | null>(null);
  const [pageSize, setPageSize] = useState<number>(DEFAULT_PAGE_SIZE);

  const searches = useSearches();

  const tracked = useTrackedRun<SearchPage>(SEARCH_RUN_SUBJECT);

  // The search this tab last ran to the end. A fixture search can finish before the first
  // poll, so this is read from the run's state, not from a "just finished" event. The run's
  // result is only used for its search id: the cards come from the server, which knows what
  // has happened to each listing since (saved, applied).
  const finishedRunId = tracked.run?.status === "succeeded" ? tracked.run.id : null;
  const finishedSearchId =
    tracked.run?.status === "succeeded" ? (tracked.run.result?.search_id ?? null) : null;
  useEffect(() => {
    if (finishedRunId === null) return;
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.searches });
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.listings });
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.sources });
  }, [finishedRunId, queryClient]);

  const starter = useStartRun<SearchCriteria, SearchPage>({
    start: (criteria, context) => startSearch(criteria, pageSize, context.headers),
    onStarted: tracked.track,
  });

  const example = useMutation<ExampleSearch, ApiError, void>({
    mutationFn: fetchExampleSearch,
    onSuccess: (answer) => {
      setEdited(criteriaToForm(answer.criteria));
      setClientErrors({});
      roleRef.current?.focus();
    },
  });

  // Which search is on screen: the one picked here (an earlier search, or another page), else
  // the one this tab just ran, else the latest the server knows.
  const latestId = searches.data?.[0]?.id ?? null;
  const searchId = selection?.searchId ?? finishedSearchId ?? latestId;
  const page = selection !== null && selection.searchId === searchId ? selection.page : 1;
  const results = useSearchPage(searchId, page, pageSize);
  const shown = results.data ?? null;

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
  const values = edited ?? baseForm;

  const serverErrors = starter.error ? apiFieldErrors(starter.error.fields) : null;
  const errors: SearchFormErrors = { ...(serverErrors?.errors ?? {}), ...clientErrors };
  const busy = starter.isStarting || tracked.isActive;

  const submit = (): void => {
    const problems = validateForm(values);
    setClientErrors(problems);
    if (Object.keys(problems).length > 0 || busy) return;
    writeStored("session", FORM_STORAGE_KEY, JSON.stringify(values));
    setSelection(null);
    starter.start(formToCriteria(values));
  };

  /** The same search again: how a source that failed or was rate limited is retried. */
  const searchAgain = (): void => {
    if (busy || !shown) return;
    writeStored("session", FORM_STORAGE_KEY, JSON.stringify(criteriaToForm(shown.criteria)));
    setSelection(null);
    setEdited(null);
    starter.start(shown.criteria);
  };

  const goToPage = (next: number): void => {
    if (searchId === null) return;
    setSelection({ searchId, page: next });
    resultsRef.current?.focus();
  };

  const useExample = (): void => {
    starter.reset();
    example.mutate();
  };

  const noSearchYet = searches.isSuccess && searches.data.length === 0 && searchId === null;
  const runFailed = tracked.run?.status === "failed" || tracked.run?.status === "interrupted";

  return (
    <div className={classes.stack}>
      <SearchForm
        values={values}
        errors={errors}
        onChange={(next) => {
          setEdited(next);
          if (Object.keys(clientErrors).length > 0) setClientErrors({});
        }}
        onSubmit={submit}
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
          description="Enter a role and a place above and choose “Search jobs”. Results from your enabled sources appear here, each labelled with where it came from. To see how it works, fill in the example: Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack Compose."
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

      {searchId !== null && results.isLoading ? <ResultsSkeleton /> : null}
      {searchId !== null ? (
        <ErrorAlert
          error={results.error}
          title="Couldn't load the results"
          onRetry={() => void results.refetch()}
          retrying={results.isFetching}
        />
      ) : null}

      {shown ? (
        <>
          {searches.data && searches.data.length > 1 ? (
            <NativeSelect
              label="Search shown"
              description="Your earlier searches are kept. Choosing one shows its stored results; nothing is searched again."
              value={String(shown.search_id)}
              onChange={(event) => {
                setSelection({ searchId: Number(event.currentTarget.value), page: 1 });
                setEdited(null);
              }}
              data={searches.data.map((search) => ({
                value: String(search.id),
                label: `${search.query} — ${formatDateTime(search.last_run_at) ?? ""} (${countLabel(search.total, "result")})`,
              }))}
              maw="40rem"
            />
          ) : null}

          <SearchSummary page={shown} onRetry={searchAgain} retrying={busy} />

          <section className={classes.stack} aria-labelledby="discovery-results-heading">
            <div className={classes.panelHeader}>
              <Title
                order={2}
                size="h4"
                id="discovery-results-heading"
                className={classes.heading}
                tabIndex={-1}
                ref={resultsRef}
              >
                Results
              </Title>
              <p className={classes.muted} role="status" data-testid="result-count">
                {countLabel(shown.total, "result")}
                {shown.pages > 1 ? ` · page ${shown.page} of ${shown.pages}` : ""}
                {results.isPlaceholderData ? " · loading…" : ""}
              </p>
            </div>

            {shown.total === 0 ? (
              <div className={classes.panel} data-testid="no-results">
                <Title order={3} size="h5" className={classes.heading}>
                  Nothing matched this search
                </Title>
                <ul className={classes.bulletList}>
                  <li>Every word of the role must be in the job title: try fewer words.</li>
                  <li>Remove a filter such as language, posting date or work mode.</li>
                  <li>
                    The sources only hold their newest listings.{" "}
                    <Link href="/jobs/sources">Add a company board or check your sources</Link>.
                  </li>
                </ul>
              </div>
            ) : (
              <ul className={classes.results} data-testid="results">
                {shown.results.map((result) => (
                  <li key={result.listing.id}>
                    <ListingCard
                      listing={result.listing}
                      match={{ matched: result.matched, unknown: result.unknown }}
                    />
                  </li>
                ))}
              </ul>
            )}

            {shown.total > 0 ? (
              <nav className={classes.pagination} aria-label="Result pages">
                <NativeSelect
                  label="Results per page"
                  value={String(pageSize)}
                  onChange={(event) => {
                    setPageSize(Number(event.currentTarget.value));
                    setSelection({ searchId: shown.search_id, page: 1 });
                  }}
                  data={PAGE_SIZES.map((size) => ({ value: String(size), label: String(size) }))}
                  w="9rem"
                />
                {shown.pages > 1 ? (
                  <Pagination
                    total={shown.pages}
                    value={shown.page}
                    onChange={goToPage}
                    getControlProps={(control) => ({ "aria-label": `${control} page` })}
                    getItemProps={(item) => ({ "aria-label": `Page ${item}` })}
                  />
                ) : null}
              </nav>
            ) : null}
          </section>
        </>
      ) : null}
    </div>
  );
}
