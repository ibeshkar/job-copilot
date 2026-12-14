// The Find jobs page: search the enabled job sources, and see the saved and imported listings.
// The page itself is a server component (title); everything that talks to the API is in the
// client component below it, which also draws the header (its "Saved searches" button needs
// the search on screen). `?view=saved` (and its filters) is read here so a link from the
// source setup screen can open the second view directly.

import type { Metadata } from "next";

import { parseJobsQuery } from "@/features/discovery/filters";

import { JobsView } from "./JobsView";

export const metadata: Metadata = { title: "Find jobs" };

type Query = Record<string, string | string[] | undefined>;

export default async function JobsPage({ searchParams }: { searchParams: Promise<Query> }) {
  const initial = parseJobsQuery(await searchParams);
  return <JobsView initialView={initial.view} initialFilters={initial.filters} />;
}
