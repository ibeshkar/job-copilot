// The Gmail application-tracking page. The server part only names the page and reads how a
// Google sign-in ended from the address (`?gmail=connected` or `?gmail=error&reason=<code>`):
// the code is mapped to a known value here, so no text from the address reaches the page.
// Everything else is the client view (src/features/gmail), which talks to the API.

import type { Metadata } from "next";

import { GmailView, parseReturnOutcome } from "@/features/gmail";

export const metadata: Metadata = { title: "Gmail tracking" };

interface GmailPageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

export default async function GmailPage({ searchParams }: GmailPageProps) {
  const returnOutcome = parseReturnOutcome(await searchParams);
  return <GmailView returnOutcome={returnOutcome} />;
}
