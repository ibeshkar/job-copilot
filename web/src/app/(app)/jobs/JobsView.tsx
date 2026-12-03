// What: the body of the Jobs page — two views behind tabs: "Search" and "Saved and imported".
// Why: search results and stored listings (imported alerts, manual entries) are different
//      questions; tabs keep one primary action per view. The chosen view is kept in the
//      address (`?view=saved`), so a reload or a shared link opens the same one.
// Used by: ./page.tsx.

"use client";

import { Tabs } from "@mantine/core";
import { useState } from "react";

import type { JobsViewName, ListingFilters } from "@/features/discovery/filters";
import { SavedListingsView } from "@/features/discovery/SavedListingsView";
import { SearchView } from "@/features/discovery/SearchView";

export interface JobsViewProps {
  initialView?: JobsViewName;
  initialFilters?: ListingFilters;
}

export function JobsView({ initialView = "search", initialFilters }: JobsViewProps) {
  const [view, setView] = useState<JobsViewName>(initialView);

  const change = (next: string | null): void => {
    const name: JobsViewName = next === "saved" ? "saved" : "search";
    setView(name);
    // Keep the address in step without a navigation (Next picks up history changes).
    window.history.replaceState(null, "", name === "saved" ? "/jobs?view=saved" : "/jobs");
  };

  return (
    <Tabs value={view} onChange={change} keepMounted={false}>
      <Tabs.List aria-label="Jobs views" mb="lg">
        <Tabs.Tab value="search">Search</Tabs.Tab>
        <Tabs.Tab value="saved">Saved and imported</Tabs.Tab>
      </Tabs.List>
      <Tabs.Panel value="search">
        <SearchView />
      </Tabs.Panel>
      <Tabs.Panel value="saved">
        <SavedListingsView initialFilters={initialFilters} />
      </Tabs.Panel>
    </Tabs>
  );
}
