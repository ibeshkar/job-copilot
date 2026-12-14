// Overview: what needs the user's attention today. The landing page after sign-in.
// Content: src/features/overview/OverviewView.tsx.

import type { Metadata } from "next";

import { OverviewView } from "@/features/overview/OverviewView";

export const metadata: Metadata = { title: "Overview" };

export default function OverviewPage() {
  return <OverviewView />;
}
