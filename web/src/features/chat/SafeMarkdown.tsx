// What: renders a copilot answer's Markdown subset: paragraphs, bullet and numbered lists,
//       headings (as bold lines), **bold**, *italic*, `inline code` and [links](https://…).
// Why: models write lists as "- Range …" lines; as plain text they read like broken
//      punctuation. The answer can quote web pages and postings, so this renderer never
//      outputs raw HTML: it only builds React elements from the text, React escapes every
//      string, and "<script>" or "<img onerror>" stay visible text. A link is made only with
//      <ExternalLink> (http(s) only, new tab, `rel="noopener noreferrer"`); a javascript: or
//      data: target shows its label as text. Bare addresses are not turned into links. The
//      text is cleaned of invisible control characters first and the block keeps
//      `data-untrusted`. No dependency: the subset is small and fixed.
// Used by: MessageList (copilot answers).

import { Fragment, type ReactNode } from "react";

import { ExternalLink } from "@/components";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import classes from "./chat.module.css";

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "h"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[]; start: number };

const BULLET = /^\s{0,3}[-*•]\s+(.*)$/;
const NUMBERED = /^\s{0,3}(\d{1,3})[.)]\s+(.*)$/;
const HEADING = /^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$/;
const CONTINUATION = /^\s{2,}\S/;

/** Splits the text into blocks. Exported for tests. */
export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  let current: Block | null = null;
  const close = (): void => {
    if (current !== null) blocks.push(current);
    current = null;
  };
  for (const line of text.split("\n")) {
    if (line.trim() === "") {
      close();
      continue;
    }
    const heading = HEADING.exec(line);
    const bullet = BULLET.exec(line);
    const numbered = NUMBERED.exec(line);
    if (heading) {
      close();
      blocks.push({ kind: "h", text: heading[1] ?? "" });
    } else if (bullet) {
      if (current?.kind !== "ul") {
        close();
        current = { kind: "ul", items: [] };
      }
      current.items.push(bullet[1] ?? "");
    } else if (numbered) {
      if (current?.kind !== "ol") {
        close();
        current = { kind: "ol", items: [], start: Number(numbered[1]) || 1 };
      }
      current.items.push(numbered[2] ?? "");
    } else if ((current?.kind === "ul" || current?.kind === "ol") && CONTINUATION.test(line)) {
      const items = current.items;
      items[items.length - 1] = `${items[items.length - 1] ?? ""} ${line.trim()}`;
    } else {
      if (current?.kind !== "p") {
        close();
        current = { kind: "p", lines: [] };
      }
      current.lines.push(line.trim());
    }
  }
  close();
  return blocks;
}

// One inline token at a time, earliest match first: code, link, bold, italic.
const INLINE =
  /`([^`\n]+)`|\[([^\]\n]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)|\*\*(?=\S)([^\n]+?)\*\*|__(?=\S)([^\n]+?)__|\*(?=[^\s*])([^*\n]+?)\*|(?<![\p{L}\p{N}_])_(?=[^\s_])([^_\n]+?)_(?![\p{L}\p{N}_])/u;

/** Turns inline marks into elements; everything else stays text. Exported for tests. */
export function renderInline(text: string, keyPrefix = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let rest = text;
  let index = 0;
  while (rest.length > 0) {
    const match = INLINE.exec(rest);
    if (match === null) {
      out.push(rest);
      break;
    }
    if (match.index > 0) out.push(rest.slice(0, match.index));
    const key = `${keyPrefix}-${index++}`;
    const [, code, label, href, bold, bold2, italic, italic2] = match;
    if (code !== undefined) {
      out.push(
        <code key={key} className={classes.inlineCode}>
          {code}
        </code>,
      );
    } else if (label !== undefined) {
      out.push(
        <ExternalLink key={key} href={href}>
          {renderInline(label, key)}
        </ExternalLink>,
      );
    } else if (bold !== undefined || bold2 !== undefined) {
      out.push(<strong key={key}>{renderInline(bold ?? bold2 ?? "", key)}</strong>);
    } else {
      out.push(<em key={key}>{renderInline(italic ?? italic2 ?? "", key)}</em>);
    }
    rest = rest.slice(match.index + match[0].length);
  }
  return out;
}

function lines(texts: string[], key: string): ReactNode {
  return texts.map((line, index) => (
    <Fragment key={`${key}-${index}`}>
      {index > 0 ? <br /> : null}
      {renderInline(line, `${key}-${index}`)}
    </Fragment>
  ));
}

export interface SafeMarkdownProps {
  text: string | null | undefined;
  className?: string;
  fallback?: ReactNode;
}

export function SafeMarkdown({ text, className, fallback = null }: SafeMarkdownProps) {
  const clean = sanitizeUntrustedText(text);
  if (!clean.trim()) return <>{fallback}</>;
  return (
    <div
      className={[classes.markdown, className].filter(Boolean).join(" ")}
      data-untrusted="true"
      dir="auto"
    >
      {parseBlocks(clean).map((block, index) => {
        const key = `b${index}`;
        switch (block.kind) {
          case "h":
            return (
              <p key={key} className={classes.markdownHeading}>
                {renderInline(block.text, key)}
              </p>
            );
          case "ul":
            return (
              <ul key={key}>
                {block.items.map((item, n) => (
                  <li key={n}>{renderInline(item, `${key}-${n}`)}</li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={key} start={block.start}>
                {block.items.map((item, n) => (
                  <li key={n}>{renderInline(item, `${key}-${n}`)}</li>
                ))}
              </ol>
            );
          default:
            return <p key={key}>{lines(block.lines, key)}</p>;
        }
      })}
    </div>
  );
}
