// What: cleans text that came from outside (job postings, emails, web results, uploaded files)
//       before it is shown.
// Why: such text is shown as plain text only. On top of that, invisible control characters can
//      reorder or hide what is displayed ("Trojan Source" style spoofing), so they are removed.

// C0/C1 control characters except tab and line feed, and the Unicode bidi embedding, override
// and isolate characters (U+202A-202E, U+2066-2069). Written as escapes so this file itself
// contains no invisible characters.
const UNSAFE_CHARACTERS =
  /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u202A-\u202E\u2066-\u2069]/g;

export interface SanitizeOptions {
  /** Cut the text after this many characters and add an ellipsis. */
  maxChars?: number;
}

/** Returns `text` with line endings normalised and unsafe invisible characters removed. */
export function sanitizeUntrustedText(
  text: string | null | undefined,
  options: SanitizeOptions = {},
): string {
  if (!text) return "";
  let clean = text.replace(/\r\n?/g, "\n").replace(UNSAFE_CHARACTERS, "");
  const { maxChars } = options;
  if (maxChars !== undefined && maxChars > 0) {
    const characters = Array.from(clean);
    if (characters.length > maxChars)
      clean = `${characters.slice(0, maxChars).join("").trimEnd()}…`;
  }
  return clean;
}
