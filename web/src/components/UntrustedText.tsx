// What: renders text that came from outside the app — a job posting, an email, a web result,
//       text extracted from an upload — as plain text.
// Why: that text is data, never markup. React escapes it, nothing is parsed as HTML or
//      Markdown, and URLs inside it are NOT turned into links (a link is only ever made on
//      purpose with <ExternalLink>). Invisible control characters are stripped.
// Rule: never use `dangerouslySetInnerHTML` (ESLint forbids it). Use this component.

import type { CSSProperties, ReactNode } from "react";

import { sanitizeUntrustedText } from "@/lib/untrusted";

import classes from "./UntrustedText.module.css";

export interface UntrustedTextProps {
  text: string | null | undefined;
  /** The element to render. Default "p". */
  as?: "p" | "div" | "span" | "blockquote" | "pre";
  /** Keep the text's own line breaks (default true). */
  preserveLineBreaks?: boolean;
  /** Show at most this many lines (the rest is cut off visually). */
  lineClamp?: number;
  /** Cut the text itself after this many characters. */
  maxChars?: number;
  /** Shown when the text is empty. */
  fallback?: ReactNode;
  className?: string;
  lang?: string;
}

export function UntrustedText({
  text,
  as: Element = "p",
  preserveLineBreaks = true,
  lineClamp,
  maxChars,
  fallback = null,
  className,
  lang,
}: UntrustedTextProps) {
  const clean = sanitizeUntrustedText(text, { maxChars });
  if (!clean) return <>{fallback}</>;
  const style = lineClamp ? ({ "--untrusted-lines": lineClamp } as CSSProperties) : undefined;
  return (
    <Element
      className={[classes.text, className].filter(Boolean).join(" ")}
      data-untrusted="true"
      data-single-line={preserveLineBreaks ? undefined : "true"}
      data-clamp={lineClamp ? "true" : undefined}
      style={style}
      lang={lang}
      dir="auto"
    >
      {clean}
    </Element>
  );
}
