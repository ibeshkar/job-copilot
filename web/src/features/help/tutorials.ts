// What: the guided tutorials on the Help page (titles, durations, steps and the real page each
//       one leads to) and the progress kept for them in this browser.
// Why: the steps are plain data so the search, the list, the player and the tests share them.
//      Progress is a small JSON object in browser storage (read and written through the
//      try/catch helpers in lib/browser-storage): a broken or blocked storage only means the
//      tutorials start again from step 1.
// Used by: TutorialPlayer.tsx, HelpView.tsx.

import {
  IconBookmark,
  IconBriefcase,
  IconBuildingSkyscraper,
  IconFileText,
  IconMail,
  IconSparkles,
  type TablerIcon,
} from "@tabler/icons-react";

export type TutorialId =
  | "save-job"
  | "review-cv"
  | "track-application"
  | "connect-gmail"
  | "research-company"
  | "daily-jobs";

export interface TutorialStep {
  heading: string;
  text: string;
  /** What to do in the practice card; read out by the live region. */
  instruction: string;
  /** Read out when the practice action was done. */
  doneText: string;
}

export interface Tutorial {
  id: TutorialId;
  title: string;
  minutes: number;
  icon: TablerIcon;
  /** The real page where this is done. */
  page: { href: string; label: string };
  steps: readonly TutorialStep[];
}

export const TUTORIALS: readonly Tutorial[] = [
  {
    id: "save-job",
    title: "Save your first job",
    minutes: 2,
    icon: IconBookmark,
    page: { href: "/jobs", label: "Find jobs" },
    steps: [
      {
        heading: "Search for a role",
        text: "Type a role and a place, then search. Find jobs asks every job source you turned on at once.",
        instruction: "Type a role in the search box above and select Search.",
        doneText: "Done: one sample role was found.",
      },
      {
        heading: "Select the bookmark",
        text: "Try it below to add this role to your Saved column.",
        instruction: "Select Save on the job card.",
        doneText: "Saved: the role is now in your Saved column.",
      },
      {
        heading: "Find it on your board",
        text: "Saved roles wait in the first column of Applications. Select a card to see its details, its fit and its next step.",
        instruction: "Select the card to open its details.",
        doneText: "Done: on your real board this opens the job's details beside the columns.",
      },
    ],
  },
  {
    id: "review-cv",
    title: "Review your CV",
    minutes: 3,
    icon: IconFileText,
    page: { href: "/cv", label: "CV Studio" },
    steps: [
      {
        heading: "Read your findings",
        text: "CV Studio reads your CV the way an applicant tracking system would and lists what could get lost, each with the vendor statement behind it.",
        instruction: "Select a finding to read what it measures.",
        doneText: "Done: each finding explains what it checks and why.",
      },
      {
        heading: "Accept a suggested fix",
        text: "A fix shows your text and the proposed text side by side. Nothing changes until you accept it, and you can always reject it.",
        instruction: "Select Accept under the proposed wording.",
        doneText: "Accepted: the fixed wording is in a new version of your CV.",
      },
      {
        heading: "Export the fixed CV",
        text: "Export the new version as a Word file or a PDF. The original upload is kept unchanged.",
        instruction: "Select Export as Word.",
        doneText: "Done: on the real page the file downloads now.",
      },
    ],
  },
  {
    id: "track-application",
    title: "Track an application",
    minutes: 2,
    icon: IconBriefcase,
    page: { href: "/board", label: "Applications" },
    steps: [
      {
        heading: "Move the card",
        text: "When you have applied, move the card to Applied. The “…” menu works with the keyboard and on touch screens; on a wide screen you can also drag it.",
        instruction: "Open the card's “…” menu and move it to Applied.",
        doneText: "Moved: the card is in Applied.",
      },
      {
        heading: "Undo a mistake",
        text: "Every move can be undone right away, and the card's history lists who moved it and why.",
        instruction: "Select Undo in the notice.",
        doneText: "Undone: the card is back where it was.",
      },
      {
        heading: "Plan the next step",
        text: "Give the card a next action and a date. Overview lists what is due, and interviews in the coming week.",
        instruction: "Type a next action, then select Save next action.",
        doneText: "Saved: the card shows the next action and its date.",
      },
    ],
  },
  {
    id: "connect-gmail",
    title: "Connect Gmail",
    minutes: 3,
    icon: IconMail,
    page: { href: "/gmail", label: "Inbox" },
    steps: [
      {
        heading: "Choose what may be read",
        text: "Only messages with one Gmail label, from the period you choose, are read. The text of an email is never stored or sent to an AI service.",
        instruction: "Pick the label the app may read.",
        doneText: "Done: only messages with that label are read.",
      },
      {
        heading: "Check what was detected",
        text: "Fixed rules look for phrases such as “invite you to an interview”. When they are sure, the card moves; when not, the update waits for you.",
        instruction: "Select Accept the move.",
        doneText: "Accepted: the card moved from Applied to Interview.",
      },
      {
        heading: "Undo a move from an email",
        text: "Moves that came from an email carry a Gmail mark and can be undone like any other.",
        instruction: "Select Undo.",
        doneText: "Undone: the card is back in Applied.",
      },
    ],
  },
  {
    id: "research-company",
    title: "Research a company",
    minutes: 2,
    icon: IconBuildingSkyscraper,
    page: { href: "/chat", label: "Copilot Chat" },
    steps: [
      {
        heading: "Ask about the company",
        text: "Ask Copilot Chat about an employer. It searches the web and answers with sources.",
        instruction: "Type a question and send it.",
        doneText: "Sent: the sample answer is below.",
      },
      {
        heading: "Read the facts and their sources",
        text: "Each fact links to the page it came from, with its date, so you can check it before an interview.",
        instruction: "Read the company card below.",
        doneText: "",
      },
      {
        heading: "Check the salary range",
        text: "A salary estimate says how many figures it found and where. With too few figures it shows no range at all.",
        instruction: "Read the salary card below.",
        doneText: "",
      },
    ],
  },
  {
    id: "daily-jobs",
    title: "Get new jobs every day",
    minutes: 2,
    icon: IconSparkles,
    page: { href: "/jobs", label: "Find jobs" },
    steps: [
      {
        heading: "Save the search",
        text: "Run a search on Find jobs, then save it under Saved searches. Only saved searches can be checked daily, up to five of them.",
        instruction: "Select Save search.",
        doneText: "Saved: the search is in your Saved searches.",
      },
      {
        heading: "Check it daily",
        text: "Switch on Check daily and pick a time. The server searches your sources at that time in your timezone, also when the app is closed, and never more than once a day.",
        instruction: "Switch on Check daily.",
        doneText: "On: this search runs every day at 07:00.",
      },
      {
        heading: "See what is new",
        text: "Jobs you haven't seen get a New badge, and Overview counts them. A job found by several sources counts once. Portals that email you alerts can add their jobs too: see Job sources.",
        instruction: "Select the New chip to list only the new jobs.",
        doneText: "Done: only the new jobs are listed.",
      },
    ],
  },
];

export function tutorialById(id: string | null | undefined): Tutorial | null {
  return TUTORIALS.find((tutorial) => tutorial.id === id) ?? null;
}

// ---------------------------------------------------------------- search

function normalise(text: string): string {
  return text.toLocaleLowerCase("en").normalize("NFKD").replace(/\p{M}/gu, "");
}

/** True when every word of `query` is in `text` (case and accents ignored). */
export function matchesQuery(text: string, query: string): boolean {
  const words = normalise(query).split(/\s+/).filter(Boolean);
  const haystack = normalise(text);
  return words.every((word) => haystack.includes(word));
}

export function searchTutorials(query: string): Tutorial[] {
  return TUTORIALS.filter((tutorial) =>
    matchesQuery([tutorial.title, ...tutorial.steps.map((step) => step.heading)].join(" "), query),
  );
}

// ---------------------------------------------------------------- progress

export interface TutorialProgress {
  /** The step shown, 0-based. */
  step: number;
  finished: boolean;
}

export type ProgressMap = Partial<Record<TutorialId, TutorialProgress>>;

/** Progress read back from storage; anything unexpected is dropped. */
export function parseProgress(raw: string | null): ProgressMap {
  if (!raw) return {};
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return {};
  }
  if (!value || typeof value !== "object") return {};
  const out: ProgressMap = {};
  for (const tutorial of TUTORIALS) {
    const entry = (value as Record<string, unknown>)[tutorial.id];
    if (!entry || typeof entry !== "object") continue;
    const { step, finished } = entry as Record<string, unknown>;
    if (typeof step !== "number" || !Number.isInteger(step)) continue;
    out[tutorial.id] = {
      step: Math.min(Math.max(step, 0), tutorial.steps.length - 1),
      finished: finished === true,
    };
  }
  return out;
}

export function progressLabel(tutorial: Tutorial, progress: TutorialProgress | undefined): string {
  if (progress?.finished) return "Done";
  if (progress && progress.step > 0) return `Step ${progress.step + 1} of ${tutorial.steps.length}`;
  return `${tutorial.minutes} min`;
}
