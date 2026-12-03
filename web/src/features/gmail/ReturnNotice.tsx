// What: tells the user how the Google sign-in ended when the browser comes back to
//       `/gmail?gmail=connected` or `/gmail?gmail=error&reason=<code>`.
// Why: the text is chosen from a fixed table by the code (return-codes.ts); nothing from the
//      address is rendered. "Connected" is only said when the server's status agrees. The
//      query string is removed once it was read, so a reload or a shared link does not show
//      the message again.
// Used by: GmailView.tsx.

"use client";

import { Button } from "@mantine/core";
import { useEffect, useState } from "react";

import { cleanReturnQuery } from "./navigation";
import { Notice } from "./Notice";
import { returnMessage, type ReturnOutcome } from "./return-codes";

export interface ReturnNoticeProps {
  outcome: ReturnOutcome | null;
  /** The server's answer to "is a mailbox connected?". */
  connected: boolean;
}

export function ReturnNotice({ outcome, connected }: ReturnNoticeProps) {
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    if (outcome !== null) cleanReturnQuery();
  }, [outcome]);

  if (outcome === null || dismissed) return null;
  // An address that claims success proves nothing: the status decides.
  if (outcome.kind === "connected" && !connected) return null;

  const text = returnMessage(outcome);
  const success = outcome.kind === "connected";
  return (
    <Notice
      tone={success ? "green" : text.setup ? "amber" : "red"}
      icon={text.setup ? "setup" : undefined}
      role={success ? "status" : "alert"}
      title={text.title}
      testId="gmail-return-notice"
    >
      <p>{text.message}</p>
      <Button variant="default" size="xs" onClick={() => setDismissed(true)}>
        Hide this message
      </Button>
    </Notice>
  );
}
