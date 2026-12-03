import type { Metadata } from "next";

import { EmptyState } from "@/components/EmptyState";
import { LinkButton } from "@/components/LinkButton";
import shell from "@/components/shell/shell.module.css";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className={shell.fullPage} id="main-content">
      <EmptyState
        title="Page not found"
        description="This address doesn't lead anywhere. It may have been moved or deleted."
        headingLevel={2}
        action={<LinkButton href="/board">Go to the board</LinkButton>}
      />
    </main>
  );
}
