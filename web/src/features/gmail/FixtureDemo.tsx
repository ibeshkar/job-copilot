// What: offline demo only — "Deliver the next sample emails".
// Why: the sample mailbox receives new mail only on request, so a demo can show an interview
//      invitation arriving and moving a card on the next sync. It is labelled as fixture data
//      and never appears for a real mailbox.
// Used by: GmailView.tsx.

"use client";

import { Button, Title } from "@mantine/core";

import { ErrorAlert, StatusBadge } from "@/components";

import classes from "./gmail.module.css";
import { Notice } from "./Notice";
import { useAdvanceFixture } from "./queries";
import type { GmailFixtureState } from "./types";

export interface FixtureDemoProps {
  fixture: GmailFixtureState;
  /** True while a sync runs: new mail should not arrive in the middle of it. */
  disabled?: boolean;
}

export function FixtureDemo({ fixture, disabled = false }: FixtureDemoProps) {
  const advance = useAdvanceFixture();
  const state = advance.data ?? fixture;
  // The server's status is newer than the last answer once it caught up.
  const current = fixture.step >= state.step ? fixture : state;

  return (
    <section className={classes.section} aria-labelledby="gmail-demo-title">
      <div className={classes.sectionHeader}>
        <Title order={2} size="h3" id="gmail-demo-title" className={classes.sectionTitle}>
          Demo: sample mailbox
        </Title>
        <StatusBadge kind="origin" value="fixture" />
      </div>
      <div className={classes.panel}>
        <p className={classes.plain}>
          This mailbox is built-in sample data with invented people and employers. New sample emails
          arrive only when you ask for them. Delivered so far: batch {current.step} of{" "}
          {current.max_step}.
        </p>
        <div className={classes.actions}>
          <Button
            variant="default"
            onClick={() => advance.mutate()}
            loading={advance.isPending}
            disabled={disabled || !current.more_mail}
          >
            Deliver the next sample emails
          </Button>
          {!current.more_mail ? (
            <p className={classes.muted}>All sample emails have been delivered.</p>
          ) : null}
        </div>
        {advance.isSuccess ? (
          <Notice tone="blue" role="status" testId="gmail-fixture-delivered">
            <p>
              Sample emails of batch {state.step} arrived in the mailbox. Press “Sync now” to pick
              them up.
            </p>
          </Notice>
        ) : null}
        <ErrorAlert error={advance.error} title="Couldn't deliver the sample emails" />
      </div>
    </section>
  );
}
