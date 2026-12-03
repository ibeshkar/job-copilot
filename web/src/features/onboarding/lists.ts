// What: small text helpers for the profile and preferences forms.
// Why: the API takes lists (target roles, locations, languages, deal-breakers); people type
//      them as one comma-separated line.

/** "Berlin,  Remote (EU)" → ["Berlin", "Remote (EU)"]. Commas, semicolons and line breaks split. */
export function parseList(text: string): string[] {
  return text
    .split(/[,;\n]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function joinList(items: readonly string[] | null | undefined): string {
  return (items ?? []).join(", ");
}

/**
 * A short, stable fingerprint of a saved value. Used as the `revision` of an unsaved edit, so
 * an edit that started from an older saved state is never laid over a newer one.
 */
export function fingerprint(value: unknown): string {
  const text = JSON.stringify(value ?? null);
  let hash = 5381;
  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(index)) | 0;
  }
  return (hash >>> 0).toString(36);
}
