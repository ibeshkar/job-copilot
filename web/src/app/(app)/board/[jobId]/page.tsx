// The job workspace: the application journey for one job (fit review → claims → draft →
// approval → export). The page itself only reads the id from the URL; everything else is the
// client component, which draws the page from `GET /api/v1/jobs/{id}/workflow`.

import type { Metadata } from "next";

import { EmptyState, LinkButton, PageHeader } from "@/components";
import { WorkspaceView } from "@/features/workspace";

export const metadata: Metadata = { title: "Job workspace" };

interface JobPageProps {
  params: Promise<{ jobId: string }>;
}

export default async function JobWorkspacePage({ params }: JobPageProps) {
  const { jobId } = await params;
  // Job ids are positive whole numbers; anything else is a wrong link, not a server call.
  const id = /^[1-9]\d{0,14}$/.test(jobId) ? Number(jobId) : null;
  if (id === null) {
    return (
      <>
        <PageHeader
          title="Job not found"
          breadcrumbs={[{ label: "Applications", href: "/board" }, { label: "Job not found" }]}
        />
        <EmptyState
          title="This link doesn't point to a job"
          description="Open the job from your board instead."
          action={<LinkButton href="/board">Back to board</LinkButton>}
        />
      </>
    );
  }
  return <WorkspaceView jobId={id} />;
}
