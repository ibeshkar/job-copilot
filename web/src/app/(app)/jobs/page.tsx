// The Jobs page: search the enabled job sources, and see the saved and imported listings.
// The page itself is a server component (title, header); everything that talks to the API is
// in the client component below it. `?view=saved` (and its filters) is read here so a link
// from the source setup screen can open the second view directly.

import type { Metadata } from "next";

import { LinkButton, PageHeader } from "@/components";
import { parseJobsQuery } from "@/features/discovery/filters";

import { JobsView } from "./JobsView";

export const metadata: Metadata = { title: "Find jobs" };

type Query = Record<string, string | string[] | undefined>;

export default async function JobsPage({ searchParams }: { searchParams: Promise<Query> }) {
  const initial = parseJobsQuery(await searchParams);
  return (
    <>
      <PageHeader
        title="Find jobs"
        description="Search the job sources you enabled, review a role against your CV, and save it to the board. Every result says where it came from, and nothing is marked as applied until you say so."
        secondaryActions={
          <LinkButton href="/jobs/sources" variant="default">
            Set up sources
          </LinkButton>
        }
      />
      <JobsView initialView={initial.view} initialFilters={initial.filters} />
    </>
  );
}
