// The interview practice page of one job (/board/<jobId>/interview). The content is a client
// component (src/features/interview): the session lives in the browser's cookie and all data
// comes through the typed API client.

import type { Metadata } from "next";

import { InterviewView } from "@/features/interview/InterviewView";

export const metadata: Metadata = { title: "Interview practice" };

/** The job number from the address, or null if it is not a positive whole number. */
function parseJobId(value: string): number | null {
  return /^[1-9]\d{0,9}$/.test(value) ? Number(value) : null;
}

export default async function InterviewPage({ params }: { params: Promise<{ jobId: string }> }) {
  const { jobId } = await params;
  return <InterviewView jobId={parseJobId(jobId)} />;
}
