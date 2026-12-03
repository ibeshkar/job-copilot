// What: the only way to link to another website.
// Why: it opens in a new tab without giving the other site a handle on this one
//      (`rel="noopener noreferrer"`), says so to everyone ("opens in new tab" as text for
//      screen readers, an icon and a tooltip for sighted users), and refuses anything that is
//      not a plain http(s) URL — then the label is shown as text, not as a link.
//      Following a link is always the user's own click; the app never opens one by itself.

import { VisuallyHidden } from "@mantine/core";
import { IconExternalLink } from "@tabler/icons-react";
import type { ReactNode } from "react";

import { parseHttpUrl } from "@/lib/url";

import classes from "./ExternalLink.module.css";

export const NEW_TAB_LABEL = "opens in new tab";

export interface ExternalLinkProps {
  /** The destination. Anything but an http(s) URL without credentials renders as plain text. */
  href: string | null | undefined;
  /** The link text. Default: the destination's host name. */
  children?: ReactNode;
  /** Also show the destination host after the text, e.g. "Apply (jobs.example.com)". */
  showHost?: boolean;
  className?: string;
}

export function ExternalLink({ href, children, showHost = false, className }: ExternalLinkProps) {
  const safe = parseHttpUrl(href);
  if (safe === null) {
    return <span className={className}>{children ?? "Link unavailable"}</span>;
  }
  return (
    <a
      href={safe.href}
      target="_blank"
      rel="noopener noreferrer"
      title={`Opens ${safe.host} in a new tab`}
      className={[classes.link, className].filter(Boolean).join(" ")}
    >
      {children ?? safe.host}
      {showHost && children ? <span className={classes.host}> ({safe.host})</span> : null}
      <IconExternalLink size="0.9em" className={classes.icon} aria-hidden="true" />
      <VisuallyHidden> ({NEW_TAB_LABEL})</VisuallyHidden>
    </a>
  );
}
