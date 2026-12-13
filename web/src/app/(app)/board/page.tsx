// The board: every application in its stage. The content is a client component
// (src/features/board/BoardView.tsx); it renders the page header with the "Add application" action.

import type { Metadata } from "next";

import { BoardView } from "@/features/board/BoardView";

export const metadata: Metadata = { title: "Applications" };

export default function BoardPage() {
  return <BoardView />;
}
