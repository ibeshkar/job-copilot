// What: the employer's mark — for now its initials in a rounded square, tinted by the name.
// Why: cards, rows and the job details show who the employer is at a glance. P3 adds the real
//      logo (loaded by the browser from the logo provider when the user allows it) and keeps
//      these initials as the fallback for an unknown domain, a failed image or offline mode.
//      Decorative: the company's name is always written next to it.
// Used by: the board cards and list, the job details drawer.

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

export interface CompanyLogoProps {
  /** The employer's name; null or empty when it is not known yet. */
  name: string | null | undefined;
  /** 24 in rows, 32 on cards (default), 40 in details. */
  size?: 24 | 32 | 40;
  className?: string;
}

export function CompanyLogo({ name, size = 32, className }: CompanyLogoProps) {
  return (
    <span
      className={[classes.logo, className].filter(Boolean).join(" ")}
      data-size={size}
      data-tone={companyTone(name)}
      aria-hidden="true"
      data-testid="company-logo"
    >
      {companyInitials(name)}
    </span>
  );
}
