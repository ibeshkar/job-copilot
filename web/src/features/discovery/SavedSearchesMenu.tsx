// What: the "Saved searches" button beside the Find jobs title and its panel: save the search
//       on screen under a name, open a saved or recent search again, rename, unsave or delete.
// Why: a search worth repeating should be one click away. Opening one shows its stored results
//      and fills the search bar with its criteria; nothing is searched again until the user
//      presses Search. Saved (pinned) searches are never pruned with the oldest ones.
//      A saved search can also be checked daily (DailySearchControls): the panel shows its time,
//      its last run, how many jobs are new, and "Run now".
// Used by: src/app/(app)/jobs/JobsView.tsx.

"use client";

import { ActionIcon, Button, Popover, TextInput, Tooltip } from "@mantine/core";
import {
  IconBookmark,
  IconBookmarkOff,
  IconCheck,
  IconPencil,
  IconTrash,
  IconX,
} from "@tabler/icons-react";
import { useId, useState, type FormEvent } from "react";

import { ErrorAlert, Icon, UntrustedText } from "@/components";

import { useSearches, useSearchMutations } from "./api";
import { DailySearchControls } from "./DailySearchControls";
import { countLabel, formatDateTime } from "./labels";
import classes from "./savedSearches.module.css";
import type { SearchSummary } from "./types";

const MAX_RECENT = 5;
const NAME_MAX = 80;

export interface SavedSearchesMenuProps {
  /** The search whose results are on screen, if any. */
  currentSearchId: number | null;
  /** Show a search's results (and its criteria in the search bar). */
  onOpen: (searchId: number) => void;
}

function searchTitle(search: SearchSummary): string {
  return search.name ?? search.query;
}

function Row({
  search,
  current,
  onOpen,
  dailyCount = 0,
}: {
  search: SearchSummary;
  current: boolean;
  onOpen: (searchId: number) => void;
  dailyCount?: number;
}) {
  const { update, remove } = useSearchMutations();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(searchTitle(search));
  const title = searchTitle(search);

  const rename = (event: FormEvent): void => {
    event.preventDefault();
    update.mutate(
      { searchId: search.id, name: name.trim() || null },
      { onSuccess: () => setRenaming(false) },
    );
  };

  return (
    <li className={classes.row} data-testid="saved-search" data-search-id={search.id}>
      {renaming ? (
        <form className={classes.renameForm} onSubmit={rename}>
          <TextInput
            label={`New name for ${title}`}
            value={name}
            maxLength={NAME_MAX}
            onChange={(event) => setName(event.currentTarget.value)}
            size="sm"
            data-autofocus
          />
          <div className={classes.rowActions}>
            <Button
              type="submit"
              size="compact-sm"
              leftSection={<Icon icon={IconCheck} size={16} />}
              loading={update.isPending}
            >
              Save name
            </Button>
            <Button
              variant="subtle"
              size="compact-sm"
              leftSection={<Icon icon={IconX} size={16} />}
              onClick={() => {
                setRenaming(false);
                setName(title);
                update.reset();
              }}
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <>
          <button
            type="button"
            className={classes.open}
            onClick={() => onOpen(search.id)}
            aria-current={current ? "true" : undefined}
          >
            <UntrustedText
              as="span"
              text={title}
              className={classes.name}
              preserveLineBreaks={false}
            />
            <span className={classes.meta}>
              {countLabel(search.total, "job")} · {formatDateTime(search.last_run_at)}
              {search.pinned && search.unseen_count > 0 ? (
                <span className={classes.newCount} data-numeric>
                  {search.unseen_count} new
                </span>
              ) : null}
            </span>
          </button>
          {search.pinned ? (
            <div className={classes.rowActions}>
              <Tooltip label="Rename">
                <ActionIcon
                  variant="subtle"
                  color="gray"
                  aria-label={`Rename ${title}`}
                  onClick={() => setRenaming(true)}
                >
                  <Icon icon={IconPencil} size={16} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label="Remove from saved searches">
                <ActionIcon
                  variant="subtle"
                  color="gray"
                  aria-label={`Remove ${title} from saved searches`}
                  loading={update.isPending}
                  onClick={() => update.mutate({ searchId: search.id, pinned: false })}
                >
                  <Icon icon={IconBookmarkOff} size={16} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label="Delete search and its results">
                <ActionIcon
                  variant="subtle"
                  color="gray"
                  aria-label={`Delete ${title}`}
                  loading={remove.isPending}
                  onClick={() => remove.mutate(search.id)}
                >
                  <Icon icon={IconTrash} size={16} />
                </ActionIcon>
              </Tooltip>
            </div>
          ) : (
            <div className={classes.rowActions}>
              <Tooltip label="Save this search">
                <ActionIcon
                  variant="subtle"
                  color="gray"
                  aria-label={`Save ${title}`}
                  loading={update.isPending}
                  onClick={() => update.mutate({ searchId: search.id, pinned: true })}
                >
                  <Icon icon={IconBookmark} size={16} />
                </ActionIcon>
              </Tooltip>
            </div>
          )}
          {search.pinned ? (
            <DailySearchControls search={search} title={title} dailyCount={dailyCount} />
          ) : null}
        </>
      )}
      <ErrorAlert error={update.error ?? remove.error} title="Couldn't change this search" />
    </li>
  );
}

export function SavedSearchesMenu({ currentSearchId, onOpen }: SavedSearchesMenuProps) {
  const titleId = useId();
  const [opened, setOpened] = useState(false);
  const searches = useSearches();
  const { update } = useSearchMutations();
  const all = searches.data ?? [];
  const pinned = all.filter((search) => search.pinned);
  const dailyCount = pinned.filter((search) => search.daily_enabled).length;
  const recent = all.filter((search) => !search.pinned).slice(0, MAX_RECENT);
  const current = all.find((search) => search.id === currentSearchId) ?? null;
  const [name, setName] = useState<string | null>(null);

  const open = (searchId: number): void => {
    setOpened(false);
    onOpen(searchId);
  };

  const saveCurrent = (event: FormEvent): void => {
    event.preventDefault();
    if (!current) return;
    update.mutate(
      { searchId: current.id, pinned: true, name: (name ?? current.query).trim() || null },
      { onSuccess: () => setName(null) },
    );
  };

  return (
    <Popover
      opened={opened}
      onChange={setOpened}
      position="bottom-start"
      width={460}
      trapFocus
      returnFocus
      withinPortal
      shadow="md"
    >
      <Popover.Target>
        <Button
          variant="default"
          className={classes.trigger}
          leftSection={<Icon icon={IconBookmark} size={20} />}
          aria-expanded={opened}
          onClick={() => setOpened((value) => !value)}
        >
          Saved searches
          {pinned.length > 0 ? (
            <span className={classes.count} data-numeric aria-label={`, ${pinned.length} saved`}>
              {pinned.length}
            </span>
          ) : null}
        </Button>
      </Popover.Target>
      <Popover.Dropdown role="dialog" aria-labelledby={titleId} className={classes.panel}>
        <p className={classes.title} id={titleId}>
          Saved searches
        </p>

        {current && !current.pinned ? (
          <form className={classes.saveForm} onSubmit={saveCurrent}>
            <TextInput
              label="Save the search on screen as"
              value={name ?? current.query}
              maxLength={NAME_MAX}
              onChange={(event) => setName(event.currentTarget.value)}
              size="sm"
            />
            <Button
              type="submit"
              size="compact-md"
              leftSection={<Icon icon={IconBookmark} size={16} />}
              loading={update.isPending}
            >
              Save search
            </Button>
            <ErrorAlert error={update.error} title="Couldn't save the search" />
          </form>
        ) : null}

        <ErrorAlert
          error={searches.error}
          title="Couldn't load your searches"
          onRetry={() => void searches.refetch()}
          retrying={searches.isFetching}
        />

        {pinned.length > 0 ? (
          <ul className={classes.list} aria-label="Saved">
            {pinned.map((search) => (
              <Row
                key={search.id}
                search={search}
                current={search.id === currentSearchId}
                onOpen={open}
                dailyCount={dailyCount}
              />
            ))}
          </ul>
        ) : searches.isSuccess ? (
          <p className={classes.empty}>
            No saved searches yet. Run a search, then save it here to come back to it.
          </p>
        ) : null}

        {recent.length > 0 ? (
          <>
            <p className={classes.subtitle}>Recent searches</p>
            <ul className={classes.list} aria-label="Recent searches">
              {recent.map((search) => (
                <Row
                  key={search.id}
                  search={search}
                  current={search.id === currentSearchId}
                  onOpen={open}
                />
              ))}
            </ul>
          </>
        ) : null}
        <p className={classes.note}>
          Opening a search shows its stored results. Nothing is searched again until you press
          Search.
        </p>
      </Popover.Dropdown>
    </Popover>
  );
}
