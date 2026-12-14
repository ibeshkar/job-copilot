// What: company logos from Logo.dev: the image address for an employer's domain, and the
//       rule for when the browser may ask for one at all.
// Why: every logo request tells Logo.dev the user's IP address and an employer's domain. So
//      the browser asks only when a publishable key is configured, the server is not in
//      offline mode, the user has not turned logos off in Settings, and the domain came from
//      the server's strict rules (app/companies/domain.py). `fallback=404` makes an unknown
//      logo an image error, and the app shows its own initials instead. No proxy, no copy.
// Used by: src/hooks/useCompanyLogos.ts, src/components/CompanyLogo.tsx, src/app/layout.tsx.

export const LOGO_HOST = "https://img.logo.dev";

/** The environment variable with the Logo.dev publishable key (read by the web server). */
export const LOGO_KEY_ENV = "NEXT_PUBLIC_LOGO_DEV_KEY";

/** A publishable key: letters, digits, "_" and "-" only (Logo.dev's start with "pk_"). */
export function cleanLogoKey(value: string | null | undefined): string | null {
  const key = (value ?? "").trim();
  return /^[A-Za-z0-9_-]{8,200}$/.test(key) ? key : null;
}

/** A bare domain the server stored ("acme.co.uk"); anything else is not sent anywhere. */
export function isLogoDomain(value: string | null | undefined): value is string {
  return (
    typeof value === "string" &&
    value.length <= 253 &&
    /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$/.test(value)
  );
}

/** The image for one employer at `px` CSS pixels (twice as many real pixels: retina). */
export function logoUrl(domain: string, key: string, px: number): string {
  const params = new URLSearchParams({
    token: key,
    size: String(px),
    retina: "true",
    format: "webp",
    fallback: "404",
  });
  return `${LOGO_HOST}/${encodeURIComponent(domain)}?${params.toString()}`;
}

export interface LogoConditions {
  key: string | null;
  /** The server's offline mode; unknown (still loading) counts as offline. */
  offline: boolean | undefined;
  /** The user's switch: true/false, or null for the default (on). Unknown counts as off. */
  preference: boolean | null | undefined;
}

/** May the browser ask Logo.dev for logos? Only when every condition is known and allows it. */
export function logosAllowed({ key, offline, preference }: LogoConditions): boolean {
  if (key === null || offline !== false || preference === undefined) return false;
  return preference !== false;
}
