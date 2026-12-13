// What: the one or two letters in the avatar, from the account's display name (or email).
// Why: only words that start with a letter count, so "Alex Novak (demo)" gives "AN" (not "A(")
//      and "Łukasz Öz" gives "ŁÖ". Bracketed words, numbers and emoji are skipped.

const LETTER = /\p{L}/u;

/** The first letters of the first and the last word that start with a letter, upper-cased. */
export function initials(name: string): string {
  const source = name.includes("@") ? (name.split("@")[0] ?? "") : name;
  const firstLetters = source
    .split(/[\s._-]+/u)
    .map((word) => Array.from(word)[0] ?? "")
    .filter((first) => LETTER.test(first));
  if (firstLetters.length === 0) return "?";
  const picked =
    firstLetters.length > 1
      ? [firstLetters[0], firstLetters[firstLetters.length - 1]]
      : firstLetters;
  return picked.join("").toLocaleUpperCase();
}
