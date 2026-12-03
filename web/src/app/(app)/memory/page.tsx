// "What I know about you": everything stored about the signed-in user, with edit, delete and
// undo, the usage summary and "Delete all my data". Content: src/features/memory/MemoryView.tsx.

import type { Metadata } from "next";

import { MemoryView } from "@/features/memory/MemoryView";

export const metadata: Metadata = { title: "What I know about you" };

export default function MemoryPage() {
  return <MemoryView />;
}
