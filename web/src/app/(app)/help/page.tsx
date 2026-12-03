// Help: how the app works, the help bot, common questions and the privacy note.
// Content: src/features/help/HelpView.tsx.

import type { Metadata } from "next";

import { HelpView } from "@/features/help/HelpView";

export const metadata: Metadata = { title: "Help" };

export default function HelpPage() {
  return <HelpView />;
}
