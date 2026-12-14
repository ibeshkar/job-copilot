// What: how the chat names a tool in plain words: a short noun for the "Used: …" line
//       ("application tracker", "salary estimate"), the Tabler icon beside it, and the
//       server's label without its leading emoji ("Estimate salaries").
// Why: the server's labels start with an emoji ("💰 Estimate salaries"). The app draws
//      icons with Tabler only, so the emoji is dropped here and an icon is chosen by the
//      tool's name. Two tools of one switch (get_applications, update_tracker) share a noun.
// Used by: ToolUseList, ToolToggles.

import {
  IconBuildingSkyscraper,
  IconCoin,
  IconFileSearch,
  IconFileText,
  IconLayoutKanban,
  IconTool,
  IconWorldSearch,
  type TablerIcon,
} from "@tabler/icons-react";

interface ToolName {
  noun: string;
  icon: TablerIcon;
}

// Keyed by the tool's name (app/tools/registry.py) and by its switch's name.
const TOOL_NAMES: Record<string, ToolName> = {
  get_applications: { noun: "application tracker", icon: IconLayoutKanban },
  update_tracker: { noun: "application tracker", icon: IconLayoutKanban },
  tracker: { noun: "application tracker", icon: IconLayoutKanban },
  estimate_salary: { noun: "salary estimate", icon: IconCoin },
  salary: { noun: "salary estimate", icon: IconCoin },
  research_company: { noun: "company research", icon: IconBuildingSkyscraper },
  company: { noun: "company research", icon: IconBuildingSkyscraper },
  fetch_job_posting: { noun: "job posting reader", icon: IconFileText },
  job_posting: { noun: "job posting reader", icon: IconFileText },
  search_my_experience: { noun: "your documents", icon: IconFileSearch },
  experience: { noun: "your documents", icon: IconFileSearch },
  search_jobs: { noun: "job search", icon: IconWorldSearch },
  job_search: { noun: "job search", icon: IconWorldSearch },
};

// Pictographs, their joiners, variation selectors and skin tones, at the start of a label.
// (Not every emoji component: digits and "#" are some, and "3D tools" must keep its "3".)
const LEADING_SYMBOLS = /^(?:[\p{Extended_Pictographic}\u{FE0F}\u{200D}\u{1F3FB}-\u{1F3FF}]|\s)+/u;

/** "💰 Estimate salaries" → "Estimate salaries". A label of symbols only is kept as is. */
export function plainToolLabel(label: string): string {
  const plain = label.replace(LEADING_SYMBOLS, "").trim();
  return plain || label.trim();
}

/** The short noun for the "Used: …" line; an unknown tool uses its label in lower case. */
export function toolNoun(name: string, label: string): string {
  const known = TOOL_NAMES[name];
  if (known) return known.noun;
  const plain = plainToolLabel(label || name.replace(/_/g, " "));
  return plain.charAt(0).toLowerCase() + plain.slice(1);
}

/** The Tabler icon for a tool or a switch; a generic tool icon when it is unknown. */
export function toolIcon(name: string): TablerIcon {
  return TOOL_NAMES[name]?.icon ?? IconTool;
}

/** "application tracker, salary estimate": each noun once, in the order the tools ran. */
export function toolNouns(tools: readonly { name: string; label: string }[]): string[] {
  const nouns: string[] = [];
  for (const tool of tools) {
    const noun = toolNoun(tool.name, tool.label);
    if (!nouns.includes(noun)) nouns.push(noun);
  }
  return nouns;
}
