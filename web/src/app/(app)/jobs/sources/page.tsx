// The source setup screen of Find jobs: which sources are searched live, what each one
// covers and allows, and — for LinkedIn, Stepstone and XING — the alert-email import and the
// link to continue on the portal.

import type { Metadata } from "next";

import { LinkButton, PageHeader } from "@/components";
import { SourcesView } from "@/features/discovery/SourcesView";

export const metadata: Metadata = { title: "Job sources" };

export default function JobSourcesPage() {
  return (
    <>
      <PageHeader
        title="Job sources"
        breadcrumbs={[{ label: "Find jobs", href: "/jobs" }, { label: "Job sources" }]}
        description="Where Find jobs looks for roles, what each source covers and how it may be used. Changes apply to your next search."
        secondaryActions={
          <LinkButton href="/jobs" variant="default">
            Back to Find jobs
          </LinkButton>
        }
      />
      <SourcesView />
    </>
  );
}
