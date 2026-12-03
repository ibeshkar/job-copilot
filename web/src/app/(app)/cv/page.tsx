// The start of "ATS CV review": upload a CV, try a sample, reopen an earlier review.
// A server component for the title only; the content talks to the API in the browser.
// `?listing=` / `?job=` come from the Jobs page and are passed on to the review that opens.

import type { Metadata } from "next";

import { StartView } from "@/features/ats/StartView";

export const metadata: Metadata = { title: "ATS CV review" };

type Query = Promise<{ job?: string | string[]; listing?: string | string[] }>;

function first(value: string | string[] | undefined): string | null {
  return (Array.isArray(value) ? value[0] : value) ?? null;
}

export default async function CvReviewPage({ searchParams }: { searchParams: Query }) {
  const { job, listing } = await searchParams;
  return <StartView job={first(job)} listing={first(listing)} />;
}
