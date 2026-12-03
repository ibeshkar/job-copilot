// What: a plain explanation for each failure code the API reports on a run or a request.
// Why: "budget_exceeded" or "deadline_exceeded" must read as what happened and what to do, and
//      the same code must read the same everywhere on the page. The API's own message (already
//      written for users) is always shown next to it — this adds the "what now".
// Used by: FailurePanel, RunNotice.

export interface FailureExplanation {
  /** What happened, as a short heading. */
  title: string;
  /** What it means for the user's work and what to do next. */
  advice: string;
  /** A page where the cause can be fixed, if any. */
  fix?: { label: string; href: string };
}

const SAVED = "Finished steps are saved and are not run again.";

const EXPLANATIONS: Record<string, FailureExplanation> = {
  budget_exceeded: {
    title: "The spending limit for this step was reached",
    advice: `The work stopped so it can't cost more than the limit set on this server. ${SAVED} Continuing starts with a fresh allowance.`,
  },
  deadline_exceeded: {
    title: "This took too long and was stopped",
    advice: `The step ran into its time limit. ${SAVED} Try again — it usually works the second time.`,
  },
  ai_service_unavailable: {
    title: "The AI service wasn't available",
    advice: `The provider didn't answer. Nothing is wrong with your data. ${SAVED} Try again in a moment.`,
  },
  ai_rate_limited: {
    title: "The AI service is limiting requests right now",
    advice: `Too many requests reached the provider at once. ${SAVED} Wait a moment, then try again.`,
  },
  ai_output_invalid: {
    title: "The AI's answer couldn't be used",
    advice: `The answer didn't have the expected form, so it was thrown away rather than shown. ${SAVED} Try again.`,
  },
  ai_output_truncated: {
    title: "The AI's answer was cut off",
    advice:
      "The answer was longer than this server allows, so trying again unchanged will be cut off the same way. A shorter posting or a higher output limit on the server helps.",
    fix: { label: "Open settings", href: "/settings" },
  },
  ai_refused: {
    title: "The AI declined this request",
    advice:
      "The model refused to answer for this input. Trying again unchanged gives the same result; check the posting text.",
  },
  ai_request_rejected: {
    title: "The AI service rejected the request",
    advice:
      "The provider didn't accept this request, so repeating it won't help. The model settings on this server may need a change.",
    fix: { label: "Open settings", href: "/settings" },
  },
  ai_auth_failed: {
    title: "The AI key was rejected",
    advice: "The provider didn't accept the key on this server. Fix the key, then continue here.",
    fix: { label: "Open settings", href: "/settings" },
  },
  configuration_error: {
    title: "The AI isn't set up on this server",
    advice: "A key or setting is missing. Once it is set up, continue here.",
    fix: { label: "Open settings", href: "/settings" },
  },
  model_configuration_error: {
    title: "The chosen AI model can't be used",
    advice: "The model configured on this server doesn't support what this step needs.",
    fix: { label: "Open settings", href: "/settings" },
  },
  input_blocked: {
    title: "This posting couldn't be processed",
    advice:
      "The text doesn't look like a job posting, or it contains something that can't be processed. Check the posting; if it is wrong, delete this job and add it again with the right text.",
  },
  fetch_failed: {
    title: "The posting's page couldn't be read",
    advice:
      "The link didn't return a readable page. Add the job again and paste the posting's text instead of the link.",
  },
  setup_incomplete: {
    title: "Your profile or documents are missing",
    advice: "The fit check compares the posting with your own documents, so it needs them first.",
    fix: { label: "Add your profile and documents", href: "/welcome" },
  },
  interrupted: {
    title: "The server restarted while this was running",
    advice: `The step was cut off before it finished. ${SAVED}`,
  },
  review_not_waiting: {
    title: "This review was already answered",
    advice: "The page shows the current state now. Nothing was lost.",
  },
  busy: {
    title: "Still working on the previous step",
    advice: "Its progress is shown on this page. Your new request was not started.",
  },
};

const FALLBACK: FailureExplanation = {
  title: "This step didn't finish",
  advice: SAVED,
};

/** The explanation for an error code; unknown codes get a neutral one. */
export function explainFailure(code: string | null | undefined): FailureExplanation {
  return (code && EXPLANATIONS[code]) || FALLBACK;
}

/** Codes that mean "the page is out of date": reload the snapshot instead of blaming the user. */
export const STALE_STATE_CODES: readonly string[] = [
  "busy",
  "not_waiting",
  "stale_revision",
  "conflict",
  "approval_required",
  "review_not_waiting",
];

export function isStaleStateCode(code: string): boolean {
  return STALE_STATE_CODES.includes(code);
}
