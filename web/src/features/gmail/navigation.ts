// What: the one place the Gmail page leaves the app: the Google sign-in.
// Why: the browser is sent (same tab, top-level navigation) only to the address the API
//      returned, and only if that address is Google's sign-in page over HTTPS. Anything else
//      is refused, so a wrong answer can never send the user to another site.
// Used by: ConsentPanel.tsx.

export const GOOGLE_SIGN_IN_HOST = "accounts.google.com";

/** The address if it is Google's sign-in page, else null. */
export function googleSignInUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    if (url.hostname !== GOOGLE_SIGN_IN_HOST) return null;
    if (url.username || url.password) return null;
    return url.href;
  } catch {
    return null;
  }
}

/** Opens `url` in this tab. Separate so tests can replace it. */
export function leaveForGoogle(url: string): void {
  window.location.assign(url);
}

/** Removes the sign-in outcome from the address bar without loading the page again. */
export function cleanReturnQuery(): void {
  if (typeof window === "undefined") return;
  if (!window.location.search) return;
  // `null` lets the Next router keep its own history state and learn the new address.
  window.history.replaceState(null, "", window.location.pathname);
}
