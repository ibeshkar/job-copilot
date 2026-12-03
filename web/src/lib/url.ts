// What: decides whether a URL from outside may become a clickable link.
// Why: only http(s) links are ever rendered. `javascript:`, `data:`, `file:` and friends are
//      dropped, and so are URLs with a user name ("https://bank.example@evil.example"), which
//      exist to mislead.

export interface SafeUrl {
  href: string;
  /** The host to show next to the link text, without "www.". */
  host: string;
}

export function parseHttpUrl(value: string | null | undefined): SafeUrl | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!/^https?:\/\//i.test(trimmed)) return null;
  try {
    const url = new URL(trimmed);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    if (url.username || url.password) return null;
    if (!url.hostname) return null;
    return { href: url.href, host: url.hostname.replace(/^www\./, "") };
  } catch {
    return null;
  }
}
