// What: the body of Find jobs — the header ("Find jobs", Saved searches, Job sources) and two
//       views behind tabs: "Search" and "Saved and imported".
// Why: search results and stored listings (imported alerts, manual entries) are different
//      questions; tabs keep one primary action per view. The chosen view, the search on
//      screen and the open role are kept in the address (`?view=saved`, `?search=ID`,
//      `?listing=ID`), so a reload or a shared link opens the same thing.
// Used by: ./page.tsx.

"use client";

import { Tabs } from "@mantine/core";
import { IconSettings } from "@tabler/icons-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { Icon, LinkButton, PageHeader } from "@/components";
import { useSearches } from "@/features/discovery/api";
import type { JobsViewName, ListingFilters } from "@/features/discovery/filters";
import { parseListingParam } from "@/features/discovery/ListingsSplit";
import { SavedListingsView } from "@/features/discovery/SavedListingsView";
import { SavedSearchesMenu } from "@/features/discovery/SavedSearchesMenu";
import { SearchView } from "@/features/discovery/SearchView";

export interface JobsViewProps {
  initialView?: JobsViewName;
  initialFilters?: ListingFilters;
}

export function JobsView({ initialView = "search", initialFilters }: JobsViewProps) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const [view, setView] = useState<JobsViewName>(initialView);
  // Opening a saved search starts the Search view afresh: its criteria replace whatever was
  // typed in the bar, even when that search is already the one on screen.
  const [opened, setOpened] = useState(0);
  const searches = useSearches();
  const currentSearchId = parseListingParam(params.get("search")) ?? searches.data?.[0]?.id ?? null;

  const change = (next: string | null): void => {
    const name: JobsViewName = next === "saved" ? "saved" : "search";
    setView(name);
    // The open role belongs to one view; the search on screen is kept for coming back.
    const query = new URLSearchParams(params.toString());
    query.delete("listing");
    if (name === "saved") query.set("view", "saved");
    else query.delete("view");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };

  const openSearch = (searchId: number): void => {
    setView("search");
    setOpened((count) => count + 1);
    router.replace(`${pathname}?search=${searchId}`, { scroll: false });
  };

  return (
    // A workspace page: it fills the window and its result list and open role scroll on
    // their own (data-fill-viewport / data-fill, see shell.module.css).
    <Tabs value={view} onChange={change} keepMounted={false} data-fill-viewport>
      <PageHeader
        title="Find jobs"
        meta={<SavedSearchesMenu currentSearchId={currentSearchId} onOpen={openSearch} />}
        secondaryActions={
          <LinkButton
            href="/jobs/sources"
            variant="subtle"
            leftSection={<Icon icon={IconSettings} size={20} />}
          >
            Job sources
          </LinkButton>
        }
        tabs={
          <Tabs.List aria-label="Find jobs views">
            <Tabs.Tab value="search">Search</Tabs.Tab>
            <Tabs.Tab value="saved">Saved and imported</Tabs.Tab>
          </Tabs.List>
        }
      />
      <Tabs.Panel value="search" data-fill>
        <SearchView key={opened} />
      </Tabs.Panel>
      <Tabs.Panel value="saved" data-fill>
        <SavedListingsView initialFilters={initialFilters} />
      </Tabs.Panel>
    </Tabs>
  );
}
