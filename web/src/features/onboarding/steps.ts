// What: the first-run sequence as data: which steps exist, which are done, which one to show.
// Why: the server decides what is complete (GET /profile/onboarding reads what is saved), so a
//      refresh or another device continues where the user left off. The step on screen comes
//      from the URL (`?step=`), so every step can be revisited and survives a reload.
// Used by: WelcomeView.tsx, SetupCallout.tsx (the board's call to action).

import type { OnboardingStatus } from "./api";

export const WIZARD_STEP_IDS = ["profile", "documents", "preferences", "job"] as const;
export type WizardStepId = (typeof WIZARD_STEP_IDS)[number];
/** What /welcome shows: one of the steps, or the summary once everything is done. */
export type WizardView = WizardStepId | "summary";

export interface WizardStep {
  id: WizardStepId;
  /** 1-based position. */
  number: number;
  label: string;
  done: boolean;
  /** Needed before a job can be analysed. */
  required: boolean;
  /** One short line about the current state, e.g. "2 documents". */
  detail: string;
}

export const WELCOME_PATH = "/welcome";

export function isWizardStepId(value: unknown): value is WizardStepId {
  return typeof value === "string" && (WIZARD_STEP_IDS as readonly string[]).includes(value);
}

export function welcomeHref(step?: WizardStepId): string {
  return step ? `${WELCOME_PATH}?step=${step}` : WELCOME_PATH;
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** The four steps with their state. `jobCount` is the number of cards on the board. */
export function wizardSteps(status: OnboardingStatus, jobCount: number): WizardStep[] {
  const steps: Omit<WizardStep, "number">[] = [
    {
      id: "profile",
      label: "Your profile",
      done: status.has_profile,
      required: true,
      detail: status.has_profile ? "Saved" : "Needed for every analysis",
    },
    {
      id: "documents",
      label: "Your CV and documents",
      done: status.has_documents,
      required: true,
      detail: status.has_documents
        ? plural(status.document_count, "document", "documents")
        : "Needed as evidence for the fit analysis",
    },
    {
      id: "preferences",
      label: "Writing preferences",
      done: status.has_preferences,
      required: false,
      detail: status.has_preferences ? "Saved" : "Optional. The defaults apply",
    },
    {
      id: "job",
      label: "Your first job",
      done: jobCount > 0,
      required: false,
      detail: jobCount > 0 ? `${plural(jobCount, "job", "jobs")} on your board` : "Paste a posting",
    },
  ];
  return steps.map((step, index) => ({ ...step, number: index + 1 }));
}

/**
 * Which view to show. A valid `?step=` always wins (revisit any step). Otherwise: the first
 * required step that is missing; then, while the board is empty, the preferences (once) and
 * the first job; and the summary when there is nothing left to do.
 */
export function resolveView(steps: readonly WizardStep[], requested: string | null): WizardView {
  if (isWizardStepId(requested)) return requested;
  const missing = steps.find((step) => step.required && !step.done);
  if (missing) return missing.id;
  const job = steps.find((step) => step.id === "job");
  if (job && !job.done) {
    const preferences = steps.find((step) => step.id === "preferences");
    return preferences && !preferences.done ? "preferences" : "job";
  }
  return "summary";
}

/** The step that follows `id` in the sequence, or null after the last one. */
export function stepAfter(id: WizardStepId): WizardStepId | null {
  return WIZARD_STEP_IDS[WIZARD_STEP_IDS.indexOf(id) + 1] ?? null;
}

/** True while a required step is missing: analyses would be refused (409 setup_incomplete). */
export function setupIncomplete(status: Pick<OnboardingStatus, "is_ready">): boolean {
  return !status.is_ready;
}

/** What is missing, in the web app's own words (the API's message is the one the chat and errors use). */
export function missingSummary(status: OnboardingStatus): string {
  if (status.is_ready) return "";
  if (!status.has_profile && !status.has_documents) {
    return "Add your profile and your CV. Job-Copilot compares every posting with them, so it has nothing to work with until they exist.";
  }
  if (!status.has_profile) {
    return "Your documents are in. Add your profile so drafts carry your name, target roles and contact details.";
  }
  return "Your profile is saved. Add your CV (or other documents about your work) so there is evidence to compare a posting with.";
}
