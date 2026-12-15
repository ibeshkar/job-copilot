// What: the global search: a header button and a command palette (Mantine Spotlight) that
//       opens with it or ⌘K / Ctrl+K. Typing searches the user's applications, job listings,
//       companies, chats, saved searches and CV files (GET /search, debounced), grouped by
//       type with logos and icons; the quick actions (Add job, Upload CV, Sync Gmail, New
//       chat, Find jobs) are listed below the results, or alone before anything is typed.
// Why: one keyboard-first way to reach anything stored. Screen readers get a combobox: the
//      search field owns a listbox of options, `aria-activedescendant` follows the arrow
//      keys, and a polite status says how many results there are. Results are the user's
//      own data (and posting titles): shown as text, never as HTML.
// Used by: src/components/shell/AppShellLayout.tsx.

"use client";

import { Kbd, Loader, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { createSpotlight, Spotlight, useSpotlight } from "@mantine/spotlight";
import { IconSearch } from "@tabler/icons-react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";

import { CompanyLogo, Icon } from "@/components";
import type { ApiError } from "@/lib/api";
import { useModKeyLabel } from "@/lib/platform";

import { fetchSearch, MAX_QUERY, searchKeys, type SearchResponse, type SearchResult } from "./api";
import {
  entryCount,
  paletteSections,
  RESULT_ICONS,
  resultText,
  safeHref,
  searchable,
  type PaletteEntry,
} from "./model";
import classes from "./search.module.css";

const [searchStore, searchPalette] = createSpotlight();

/** Opens and closes the palette from anywhere (the header button, tests). */
export const openSearch = searchPalette.open;
export const closeSearch = searchPalette.close;

const DEBOUNCE_MS = 200;
export const SEARCH_LABEL = "Search applications, jobs, companies, chats and CV files";

/** The header's search button. Its name contains its visible text, the shortcut included
 *  ("Open search ⌘K"), so speech input and axe's label-in-name rule (WCAG 2.5.3) both match. */
export function SearchButton() {
  const shortcut = useModKeyLabel("K"); // null until the browser knows the platform
  return (
    <UnstyledButton
      className={classes.trigger}
      onClick={searchPalette.open}
      aria-label={shortcut ? `Open search ${shortcut}` : "Open search"}
      aria-haspopup="dialog"
      aria-keyshortcuts="Meta+K Control+K"
      data-testid="header-search"
    >
      <Icon icon={IconSearch} size={20} />
      <span className={classes.triggerText}>Search</span>{" "}
      {shortcut ? (
        <Kbd className={classes.triggerKbd} size="xs" aria-hidden>
          {shortcut}
        </Kbd>
      ) : null}
    </UnstyledButton>
  );
}

function ResultIcon({ result }: { result: SearchResult }) {
  const glyph = RESULT_ICONS[result.type];
  if (glyph === null && result.company) {
    return <CompanyLogo name={result.company} domain={result.company_domain} size={32} />;
  }
  return (
    <span className={classes.typeIcon}>
      <Icon icon={glyph ?? IconSearch} size={16} />
    </span>
  );
}

export function GlobalSearch() {
  const router = useRouter();
  const listId = `global-search-${useId().replace(/:/g, "")}`;
  const optionId = (index: number): string => `${listId}-option-${index}`;
  const [query, setQuery] = useState("");
  const [debounced] = useDebouncedValue(query.trim().slice(0, MAX_QUERY), DEBOUNCE_MS);
  const { opened, selected } = useSpotlight(searchStore);
  const asked = opened && searchable(debounced);

  const search = useQuery<SearchResponse, ApiError>({
    queryKey: searchKeys.query(debounced),
    queryFn: ({ signal }) => fetchSearch(debounced, signal),
    enabled: asked,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
  });
  // The groups for what is typed now; older results stay on screen while the next ones load.
  const typed = searchable(query);
  const groups = typed && search.data ? search.data.groups : [];
  const sections = paletteSections(typed ? query : "", groups);
  const total = entryCount(sections);
  const resultCount = sections.reduce(
    (count, section) => count + section.entries.filter((e) => e.kind === "result").length,
    0,
  );
  const waiting = typed && (debounced !== query.trim().slice(0, MAX_QUERY) || search.isFetching);
  const settled = typed && !waiting && search.data?.query === debounced;

  // When the list changes, the first entry is the one Enter opens.
  const listKey = sections.map((s) => `${s.key}:${s.entries.length}`).join("|");
  useEffect(() => {
    if (!opened) return;
    searchStore.setState((state) => ({ ...state, selected: total > 0 ? 0 : -1 }));
  }, [listKey, opened, total]);

  const open = (href: string): void => router.push(safeHref(href));

  const renderEntry = (entry: PaletteEntry) => {
    const id = optionId(entry.index);
    const common = {
      // Spotlight.Action keeps `id` for itself, so the option's id (for aria-activedescendant)
      // is set on the element directly.
      ref: (node: HTMLButtonElement | null) => node?.setAttribute("id", id),
      role: "option",
      "aria-selected": selected === entry.index,
      "data-selected": selected === entry.index || undefined,
      className: classes.option,
    } as const;
    if (entry.kind === "action") {
      const { action } = entry;
      return (
        <Spotlight.Action
          key={`action-${action.id}`}
          {...common}
          label={action.label}
          description={action.description}
          leftSection={
            <span className={classes.typeIcon}>
              <Icon icon={action.icon} size={16} />
            </span>
          }
          onClick={() => open(action.href)}
        />
      );
    }
    const { label, secondary } = resultText(entry.result);
    return (
      <Spotlight.Action
        key={`${entry.result.type}-${entry.result.id}`}
        {...common}
        label={label}
        description={secondary || undefined}
        leftSection={<ResultIcon result={entry.result} />}
        onClick={() => open(entry.result.href)}
      />
    );
  };

  const status = !typed
    ? ""
    : waiting
      ? "Searching…"
      : search.error
        ? "Search isn't available right now."
        : settled
          ? resultCount
            ? `${resultCount} result${resultCount === 1 ? "" : "s"}`
            : "No matches in your data"
          : "";

  return (
    <Spotlight.Root
      store={searchStore}
      query={query}
      onQueryChange={setQuery}
      shortcut={["mod + K"]}
      // ⌘K / Ctrl+K works from inside text fields too (Mantine ignores them by default).
      tagsToIgnore={[]}
      scrollable
      maxHeight="min(60vh, 520px)"
      title="Search"
      classNames={{ header: classes.srOnlyHeader, title: classes.srOnlyHeader }}
      data-testid="global-search"
    >
      <Spotlight.Search
        placeholder="Search your applications, jobs, companies…"
        aria-label={SEARCH_LABEL}
        role="combobox"
        aria-expanded={opened}
        aria-controls={listId}
        aria-autocomplete="list"
        onKeyDown={(event) => {
          // Spotlight moves its selection without telling subscribers; announce the new
          // active option once its own handler (which runs after this one) has moved it.
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            queueMicrotask(() => searchStore.setState((state) => ({ ...state })));
          }
        }}
        aria-activedescendant={selected >= 0 && selected < total ? optionId(selected) : undefined}
        maxLength={MAX_QUERY}
        leftSection={
          waiting ? <Loader size={16} aria-hidden /> : <Icon icon={IconSearch} size={20} />
        }
      />
      <VisuallyHidden role="status" aria-live="polite">
        {status}
      </VisuallyHidden>
      {typed && !waiting && search.error ? (
        <p className={classes.message}>
          Search isn&apos;t available right now. Try again in a moment.
        </p>
      ) : null}
      {typed && settled && !resultCount ? (
        <p className={classes.message} data-testid="global-search-empty">
          No applications, jobs, companies, chats or CV files match “{query.trim()}”.
        </p>
      ) : null}
      {!typed && query.trim() ? (
        <p className={classes.message}>Type at least 2 characters to search your data.</p>
      ) : null}
      <Spotlight.ActionsList id={listId} role="listbox" aria-label="Search results and actions">
        {sections.map((section) => (
          <Spotlight.ActionsGroup
            key={section.key}
            label={section.label}
            role="group"
            aria-label={section.label}
          >
            {section.entries.map(renderEntry)}
          </Spotlight.ActionsGroup>
        ))}
      </Spotlight.ActionsList>
      <Spotlight.Footer className={classes.footer} aria-hidden>
        <span>
          <Kbd size="xs">↑</Kbd> <Kbd size="xs">↓</Kbd> to move
        </span>
        <span>
          <Kbd size="xs">Enter</Kbd> to open
        </span>
        <span>
          <Kbd size="xs">Esc</Kbd> to close
        </span>
      </Spotlight.Footer>
    </Spotlight.Root>
  );
}
