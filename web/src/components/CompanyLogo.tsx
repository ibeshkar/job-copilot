// What: the employer's mark: its logo from Logo.dev when allowed, otherwise its initials in a
//       rounded square tinted by the name.
// Why: cards, rows and details show who the employer is at a glance. The logo comes straight
//      from Logo.dev to the browser (hotlinked, no proxy, no copy), and only when a key is
//      configured, the server is online, the user has not turned logos off in Settings and the
//      server found the employer's domain by its strict rules (src/lib/logos.ts). An unknown
//      logo answers 404 (`fallback=404`) and an error of any kind shows the initials, once:
//      there is no retry. Only the app's origin is sent as referrer, never the page address.
// Used by: the board cards and list, the job details and its drawer, Find jobs, the Inbox
//          (Gmail evidence and review), the interview pages, the chat's approval card.

"use client";

import { useState } from "react";

import { useCompanyLogos } from "@/hooks/useCompanyLogos";
import { isLogoDomain, logoUrl } from "@/lib/logos";
import { toneNames, type ToneName } from "@/theme/tokens";

import classes from "./CompanyLogo.module.css";

/** Legal forms that say nothing about the company: skipped when picking the letters. */
const LEGAL_FORMS = new Set([
  "ag",
  "co",
  "corp",
  "gmbh",
  "inc",
  "kg",
  "llc",
  "ltd",
  "plc",
  "sa",
  "sarl",
  "se",
  "ug",
  "&",
]);
const LETTER_OR_DIGIT = /[\p{L}\p{N}]/u;

/** "Kontor Bank AG" → "KB", "Tidewater Labs" → "TL", "Nordlicht" → "N"; "?" when unknown. */
export function companyInitials(name: string | null | undefined): string {
  const words = (name ?? "")
    .split(/[\s,./()-]+/u)
    .filter((word) => word && !LEGAL_FORMS.has(word.toLocaleLowerCase().replace(/\.$/, "")));
  const firsts = words
    .map((word) => Array.from(word).find((char) => LETTER_OR_DIGIT.test(char)) ?? "")
    .filter(Boolean);
  if (firsts.length === 0) return "?";
  return firsts.slice(0, 2).join("").toLocaleUpperCase();
}

/** The same name always gets the same tint (neutral is left for "unknown"). */
export function companyTone(name: string | null | undefined): ToneName {
  const palette = toneNames.filter((tone) => tone !== "neutral" && tone !== "red");
  const key = (name ?? "").trim().toLocaleLowerCase();
  if (!key) return "neutral";
  let hash = 0;
  for (const char of key) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return palette[hash % palette.length] ?? "neutral";
}

export type CompanyLogoSize = 24 | 32 | 40 | 48;

export interface CompanyLogoViewProps {
  /** The employer's name; null or empty when it is not known yet. */
  name: string | null | undefined;
  /** The logo image to try, or null for initials only. */
  src: string | null;
  /** 24 in rows, 32 on cards (default), 40 in the drawer, 48 in the job details. */
  size?: CompanyLogoSize;
  /** True (default) when the name is written next to the mark: then it is decorative. */
  nameShown?: boolean;
  /** Inside a line of text ("For Android Engineer at ▣ Kontor Bank"): aligned with it. */
  inline?: boolean;
  className?: string;
}

/** The mark itself, given the image to try (tested on its own; see CompanyLogo below). */
export function CompanyLogoView({
  name,
  src,
  size = 32,
  nameShown = true,
  inline = false,
  className,
}: CompanyLogoViewProps) {
  // The address that failed: that image is never asked for again by this mark.
  const [failed, setFailed] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<string | null>(null);
  const image = src !== null && src !== failed ? src : null;
  const label = name ? `${name} logo` : "Company logo";

  return (
    <span
      className={[classes.logo, className].filter(Boolean).join(" ")}
      data-size={size}
      data-inline={inline || undefined}
      data-tone={companyTone(name)}
      data-kind={image ? "image" : "initials"}
      data-loaded={image !== null && loaded === image ? "" : undefined}
      {...(nameShown ? { "aria-hidden": true } : image ? {} : { role: "img", "aria-label": label })}
      data-testid="company-logo"
    >
      {/* Shown until the image has arrived, and for good if it fails. Drawn by CSS from the
          attribute, so "at ▣ Kontor Bank" reads and copies as "at Kontor Bank". */}
      <span className={classes.initials} data-initials={companyInitials(name)} aria-hidden="true" />
      {image ? (
        // A plain <img>: Logo.dev's terms forbid proxying its images (no next/image optimiser).
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={image}
          className={classes.image}
          src={image}
          alt={nameShown ? "" : label}
          width={size}
          height={size}
          loading="lazy"
          decoding="async"
          referrerPolicy="origin"
          draggable={false}
          onLoad={() => setLoaded(image)}
          onError={() => setFailed(image)}
        />
      ) : null}
    </span>
  );
}

export interface CompanyLogoProps extends Omit<CompanyLogoViewProps, "src"> {
  /** The employer's web domain as the API gives it (`company_domain`); null: initials. */
  domain?: string | null;
}

export function CompanyLogo({ domain, size = 32, ...props }: CompanyLogoProps) {
  const logos = useCompanyLogos();
  const src =
    logos.enabled && logos.key && isLogoDomain(domain) ? logoUrl(domain, logos.key, size) : null;
  return <CompanyLogoView {...props} size={size} src={src} />;
}
