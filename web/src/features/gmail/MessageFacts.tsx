// What: what is known about one email: subject, kind, sender domain, date, and the evidence
//       found in it (matched words, reference number, employer, role).
// Why: every decision on this page is shown with the evidence behind it. All of it comes
//      from email, so it is rendered as plain text through <UntrustedText>.
// Used by: PreviewResults, ReviewQueue, MoveTimeline.

import { UntrustedText } from "@/components";

import { formatDateTime } from "./format";
import classes from "./gmail.module.css";

export interface MessageLike {
  subject: string;
  kind_label: string;
  direction: "sent" | "received";
  sender_domain: string;
  date: string;
  confidence?: number;
}

/** Subject line plus one row of facts: kind, direction and domain, date. */
export function MessageSummary({ message }: { message: MessageLike }) {
  const domain = message.sender_domain || "an unknown address";
  return (
    <div>
      <UntrustedText
        as="div"
        text={message.subject}
        className={classes.subject}
        preserveLineBreaks={false}
        fallback={<div className={classes.subject}>(no subject)</div>}
      />
      <ul className={classes.meta} aria-label="About this email">
        <li>
          <UntrustedText as="span" text={message.kind_label} preserveLineBreaks={false} />
        </li>
        <li>
          {message.direction === "sent" ? "You sent it to " : "Received from "}
          <UntrustedText as="span" text={domain} preserveLineBreaks={false} />
        </li>
        <li>
          <time dateTime={message.date}>{formatDateTime(message.date)}</time>
        </li>
        {typeof message.confidence === "number" ? (
          <li>Rule confidence {Math.round(message.confidence * 100)}%</li>
        ) : null}
      </ul>
    </div>
  );
}

export interface EvidenceFactsProps {
  signals?: readonly string[];
  reqId?: string | null;
  employer?: string | null;
  role?: string | null;
}

/** The matched words and the extracted reference number, employer and role. */
export function EvidenceFacts({ signals = [], reqId, employer, role }: EvidenceFactsProps) {
  if (signals.length === 0 && !reqId && !employer && !role) return null;
  return (
    <dl className={classes.detail}>
      {employer ? (
        <>
          <dt>Employer</dt>
          <dd>
            <UntrustedText as="span" text={employer} preserveLineBreaks={false} />
          </dd>
        </>
      ) : null}
      {role ? (
        <>
          <dt>Role</dt>
          <dd>
            <UntrustedText as="span" text={role} preserveLineBreaks={false} />
          </dd>
        </>
      ) : null}
      {reqId ? (
        <>
          <dt>Reference number</dt>
          <dd>
            <UntrustedText as="span" text={reqId} preserveLineBreaks={false} />
          </dd>
        </>
      ) : null}
      {signals.length > 0 ? (
        <>
          <dt>Matched words</dt>
          <dd>
            <ul className={classes.signals}>
              {signals.map((signal, index) => (
                <li key={`${index}-${signal}`} className={classes.signal}>
                  <UntrustedText as="span" text={signal} preserveLineBreaks={false} />
                </li>
              ))}
            </ul>
          </dd>
        </>
      ) : null}
    </dl>
  );
}
