// What: the follow-up questions offered under the newest answer, from fixed templates keyed by
//       the tools that answer used ("Compare with N26", "Draft a salary reply", …).
// Why: a follow-up is a shortcut for typing, not a model's idea: it costs no model call to
//      make (RULES: no redesign feature adds one). Clicking one sends its prompt as the user's
//      next message, the same as typing it. Names in them come from the user's own board or
//      the tool's card, cleaned and cut short.
// Used by: MessageList.

import { sanitizeUntrustedText } from "@/lib/untrusted";

import type { ToolUse } from "./api";

export interface FollowUp {
  /** What the chip says. */
  label: string;
  /** What is sent when it is clicked. */
  prompt: string;
}

export const MAX_FOLLOW_UPS = 3;

const BY_TOOL: Record<string, FollowUp[]> = {
  search_jobs: [{ label: "Which fits me best?", prompt: "Which of these jobs fits me best?" }],
  get_applications: [
    { label: "What should I do next?", prompt: "What should I do next on my board?" },
  ],
  fetch_job_posting: [{ label: "How well do I fit?", prompt: "How well do I fit this role?" }],
  search_my_experience: [
    { label: "Turn this into CV bullets", prompt: "Turn this into two CV bullets." },
  ],
};

function clean(name: string | null | undefined): string {
  return sanitizeUntrustedText(name, { maxChars: 40 }).replace(/\s+/g, " ").trim();
}

/**
 * The follow-ups for one answer.
 *
 * @param tools the answer's tool uses (their cards name the company)
 * @param boardCompanies the employers on the user's board, most recent first
 */
export function followUps(tools: ToolUse[], boardCompanies: string[]): FollowUp[] {
  const out: FollowUp[] = [];
  // Answers with a card first: their follow-ups are about what the user is looking at.
  const ordered = [...tools.filter((t) => t.card), ...tools.filter((t) => !t.card)];
  for (const tool of ordered) {
    const card = tool.card;
    if (card?.kind === "salary") {
      const own = clean(card.company).toLocaleLowerCase();
      const other = boardCompanies
        .map(clean)
        .find((name) => name && name.toLocaleLowerCase() !== own);
      if (other) {
        out.push({ label: `Compare with ${other}`, prompt: `Compare this salary with ${other}.` });
      }
      out.push({
        label: "Draft a salary reply",
        prompt: "Draft a short reply to the recruiter about my salary expectations.",
      });
    } else if (card?.kind === "company") {
      const name = clean(card.name);
      out.push({ label: "What do they build?", prompt: `What does ${name} build?` });
      out.push({
        label: "Prepare interview questions",
        prompt: `Prepare interview questions for ${name}.`,
      });
    } else {
      out.push(...(BY_TOOL[tool.name] ?? []));
    }
  }
  const seen = new Set<string>();
  return out
    .filter((item) => !seen.has(item.label) && seen.add(item.label))
    .slice(0, MAX_FOLLOW_UPS);
}
