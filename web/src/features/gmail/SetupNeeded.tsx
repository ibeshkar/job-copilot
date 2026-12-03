// What: the state "this server cannot connect a mailbox yet".
// Why: a missing Google sign-in configuration is the administrator's job. The page says so,
//      names the missing settings, and offers "Check again" instead of a button that fails.

import { Button } from "@mantine/core";

import classes from "./gmail.module.css";
import { Notice } from "./Notice";

export interface SetupNeededProps {
  /** The setting names the server reports as missing (`missing_settings`). */
  missing: readonly string[];
  /** The server's own sentence, when a request was refused. */
  message?: string | null;
  onRecheck: () => void;
  rechecking?: boolean;
}

export function SetupNeeded({ missing, message, onRecheck, rechecking = false }: SetupNeededProps) {
  return (
    <Notice
      tone="amber"
      icon="setup"
      title="The administrator has not set up Gmail on this server"
      testId="gmail-setup-needed"
    >
      <p>
        Connecting a mailbox needs a Google sign-in configuration that only the person who runs this
        server can add. Nothing is wrong with your account, and nothing was connected.
      </p>
      {message ? <p>{message}</p> : null}
      {missing.length > 0 ? (
        <>
          <p>Missing server settings:</p>
          <ul aria-label="Missing server settings">
            {missing.map((name) => (
              <li key={name}>
                <code className={classes.code}>{name}</code>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      <p>
        The setup steps are in <code className={classes.code}>docs/GMAIL_SETUP.md</code> of the
        project.
      </p>
      <Button variant="default" size="xs" onClick={onRecheck} loading={rechecking}>
        Check again
      </Button>
    </Notice>
  );
}
