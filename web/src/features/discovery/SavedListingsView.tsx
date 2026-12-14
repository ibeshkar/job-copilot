// What: the "Saved and imported" view of Find jobs — every stored listing with filters by
//       label, beside the open one (SplitView), a form to add a role by hand, and removal
//       with confirmation.
// Why: imported job alerts and manual entries have no search to appear in; this is where
//      they are found, each labelled with where it came from. Search matches are stored
//      here too, so a role seen once can be found again.
// Used by: src/app/(app)/jobs/JobsView.tsx.

"use client";

import { Button, NativeSelect, Pagination, Skeleton, TextInput, Title } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconPlus } from "@tabler/icons-react";
import { useRef, useState } from "react";

import { EmptyState, ErrorAlert, Icon, LinkButton } from "@/components";

import { DEFAULT_PAGE_SIZE, useListings } from "./api";
import { NO_FILTERS, type ListingFilters } from "./filters";
import classes from "./discovery.module.css";
import { countLabel, SOURCE_KIND_LABELS } from "./labels";
import { ListingsSplit } from "./ListingsSplit";
import { ManualEntryForm } from "./ManualEntryForm";
import results from "./results.module.css";
import type { SourceKind } from "./types";

const PROVIDERS: { value: string; label: string }[] = [
  { value: "", label: "Any source" },
  { value: "arbeitnow", label: "Arbeitnow" },
  { value: "greenhouse", label: "Greenhouse boards" },
  { value: "linkedin", label: "LinkedIn" },
  { value: "stepstone", label: "Stepstone" },
  { value: "xing", label: "XING" },
  { value: "manual", label: "Manual entry" },
];

const KINDS: { value: SourceKind | ""; label: string }[] = [
  { value: "", label: "Any origin" },
  { value: "live_search", label: SOURCE_KIND_LABELS.live_search.label },
  { value: "imported_alert", label: SOURCE_KIND_LABELS.imported_alert.label },
  { value: "manual_entry", label: SOURCE_KIND_LABELS.manual_entry.label },
];

function isFiltered(filters: ListingFilters): boolean {
  return Object.values(filters).some((value) => value !== "");
}

export interface SavedListingsViewProps {
  /** Filters to start with, e.g. from a link on the source setup screen. */
  initialFilters?: Partial<ListingFilters>;
}

export function SavedListingsView({ initialFilters }: SavedListingsViewProps) {
  const [filters, setFilters] = useState<ListingFilters>({ ...NO_FILTERS, ...initialFilters });
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  // Typing in the text filter asks the server once the typing pauses.
  const [debouncedQ] = useDebouncedValue(filters.q, 300);
  const applied: ListingFilters = { ...filters, q: debouncedQ };
  const listings = useListings(applied, page, DEFAULT_PAGE_SIZE);
  const data = listings.data ?? null;
  const filtered = isFiltered(applied);

  const change = <K extends keyof ListingFilters>(key: K, value: ListingFilters[K]): void => {
    setFilters((current) => ({ ...current, [key]: value }));
    setPage(1);
    setMessage(null);
  };
  const clear = (): void => {
    setFilters(NO_FILTERS);
    setPage(1);
  };

  return (
    <div className={classes.stack} data-fill>
      <div className={classes.panelHeader}>
        <div>
          <Title order={2} size="h4" className={classes.heading} tabIndex={-1} ref={headingRef}>
            Saved and imported listings
          </Title>
          <p className={classes.muted}>
            Roles from your searches, your imported job-alert emails and the ones you added by hand.
          </p>
        </div>
        <Button leftSection={<Icon icon={IconPlus} size={16} />} onClick={() => setAdding(true)}>
          Add a role by hand
        </Button>
      </div>

      <form
        className={`${classes.panel} ${classes.filters}`}
        aria-label="Filter listings"
        onSubmit={(event) => event.preventDefault()}
      >
        <TextInput
          label="Title or company contains"
          name="q"
          autoComplete="off"
          value={filters.q}
          onChange={(event) => change("q", event.currentTarget.value)}
          maxLength={100}
        />
        <NativeSelect
          label="Origin"
          value={filters.sourceKind}
          onChange={(event) => change("sourceKind", event.currentTarget.value as SourceKind | "")}
          data={KINDS}
        />
        <NativeSelect
          label="Source"
          value={filters.provider}
          onChange={(event) => change("provider", event.currentTarget.value)}
          data={PROVIDERS}
        />
        <NativeSelect
          label="Data"
          value={filters.dataOrigin}
          onChange={(event) =>
            change("dataOrigin", event.currentTarget.value as ListingFilters["dataOrigin"])
          }
          data={[
            { value: "", label: "Live and fixture" },
            { value: "live", label: "Live only" },
            { value: "fixture", label: "Fixture data only" },
          ]}
        />
        <NativeSelect
          label="Board"
          value={filters.saved}
          onChange={(event) =>
            change("saved", event.currentTarget.value as ListingFilters["saved"])
          }
          data={[
            { value: "", label: "Any" },
            { value: "yes", label: "On my board" },
            { value: "no", label: "Not on my board" },
          ]}
        />
        {filtered ? (
          <Button variant="default" onClick={clear}>
            Clear filters
          </Button>
        ) : null}
      </form>

      <p className={classes.muted} role="status" data-testid="listing-count">
        {message ? `${message} ` : null}
        {data
          ? `${countLabel(data.total, "listing")}${
              applied.alertImport ? " from the job-alert email opened in the Inbox" : ""
            }${filtered ? " match your filters" : ""}${
              data.pages > 1 ? ` · page ${data.page} of ${data.pages}` : ""
            }${listings.isPlaceholderData ? " · loading…" : ""}`
          : null}
      </p>

      <ErrorAlert
        error={listings.error}
        title="Couldn't load your listings"
        onRetry={() => void listings.refetch()}
        retrying={listings.isFetching}
      />

      {listings.isLoading ? (
        <div className={classes.results} role="status" aria-label="Loading listings">
          {[0, 1, 2].map((index) => (
            <div key={index} className={classes.card}>
              <Skeleton height={20} width="50%" />
              <Skeleton height={14} width="30%" />
              <Skeleton height={40} />
            </div>
          ))}
        </div>
      ) : null}

      {data && data.total === 0 && !filtered ? (
        <EmptyState
          title="Nothing stored yet"
          description="Roles appear here after a search, after you import a portal's job-alert emails, or when you add one by hand."
          action={
            <LinkButton href="/jobs/sources" variant="default">
              Set up alert import
            </LinkButton>
          }
          secondaryAction={
            <Button variant="subtle" onClick={() => setAdding(true)}>
              Add a role by hand
            </Button>
          }
        />
      ) : null}

      {data && data.total === 0 && filtered ? (
        <div className={classes.panel} data-testid="no-matches">
          <p className={classes.text}>No listing matches these filters.</p>
          <div>
            <Button variant="default" onClick={clear}>
              Clear filters
            </Button>
          </div>
        </div>
      ) : null}

      {data && data.items.length > 0 ? (
        <ListingsSplit
          listLabel="Saved and imported listings"
          backLabel="Back to the listings"
          allowDelete
          items={data.items.map((listing) => ({ listing }))}
          head={
            <h3 className={results.listTitle} data-testid="listings">
              {countLabel(data.total, "listing")}
            </h3>
          }
          footer={
            data.pages > 1 ? (
              <nav className={classes.pagination} aria-label="Listing pages">
                <Pagination
                  total={data.pages}
                  value={data.page}
                  onChange={(next) => {
                    setPage(next);
                    headingRef.current?.focus();
                  }}
                  getControlProps={(control) => ({ "aria-label": `${control} page` })}
                  getItemProps={(item) => ({ "aria-label": `Page ${item}` })}
                />
              </nav>
            ) : null
          }
        />
      ) : null}

      <ManualEntryForm
        opened={adding}
        onClose={() => setAdding(false)}
        onAdded={(answer) => {
          setAdding(false);
          setPage(1);
          setMessage(
            answer.created
              ? "Role added as a manual entry."
              : "That link matched a listing you already had; it was updated.",
          );
        }}
      />
    </div>
  );
}
