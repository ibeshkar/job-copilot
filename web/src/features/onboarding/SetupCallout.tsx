// What: the board's call to action while the first-run steps are incomplete.
// Why: a signed-in user without a profile or documents must see the one next thing to do. It
//      is a link, not a redirect: the board stays reachable and nothing loops.
// Used by: src/features/board/BoardView.tsx.

import { Text, Title } from "@mantine/core";
import { IconCircle, IconCircleCheck } from "@tabler/icons-react";

import { LinkButton } from "@/components";

import type { OnboardingStatus } from "./api";
import { missingSummary, welcomeHref } from "./steps";
import classes from "./welcome.module.css";

export interface SetupCalloutProps {
  status: OnboardingStatus;
  /** True when the board has no cards yet (a brand-new account). */
  boardEmpty: boolean;
}

export function SetupCallout({ status, boardEmpty }: SetupCalloutProps) {
  if (status.is_ready) return null;
  const fresh = !status.has_profile && !status.has_documents && boardEmpty;
  const items = [
    { label: "Your profile", done: status.has_profile },
    { label: "Your CV or another document about your work", done: status.has_documents },
  ];
  return (
    <section
      className={classes.callout}
      aria-labelledby="setup-callout-title"
      data-testid="setup-callout"
    >
      <Title order={2} size="h3" id="setup-callout-title" className={classes.calloutTitle}>
        {fresh ? "Welcome. Start by telling Job-Copilot about you" : "Finish setting up"}
      </Title>
      <Text size="sm">{missingSummary(status)}</Text>
      <ul className={classes.checklist}>
        {items.map((item) => (
          <li key={item.label} className={classes.checkItem} data-done={item.done}>
            {item.done ? (
              <IconCircleCheck size={18} aria-hidden="true" />
            ) : (
              <IconCircle size={18} aria-hidden="true" />
            )}
            <span>
              {item.label}: <strong>{item.done ? "done" : "to do"}</strong>
            </span>
          </li>
        ))}
      </ul>
      <Text size="sm" c="dimmed">
        It takes a few minutes. Then you paste a job posting and get a fit analysis with evidence
        from your own documents.
      </Text>
      <div>
        <LinkButton href={welcomeHref(status.next_step ?? undefined)}>
          {fresh ? "Get started" : "Continue setup"}
        </LinkButton>
      </div>
    </section>
  );
}
