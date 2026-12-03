// What: a note above the chat while the user's profile or documents are missing, with a link
//       to finish the setup.
// Why: the copilot still helps with companies and job ads without them, but it can't answer
//      questions about the user's own experience yet. Saying so up front is better than an
//      answer that doesn't know them. It is a note, not a gate: the chat stays usable.
// Used by: ChatView.

"use client";

import { IconInfoCircle } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";

import { LinkButton } from "@/components";
import type { ApiError } from "@/lib/api";

import { fetchOnboarding, onboardingKeys, type OnboardingStatus } from "../onboarding/api";
import { welcomeHref } from "../onboarding/steps";
import classes from "./chat.module.css";

export const SETUP_NOTICE_TEXT =
  "I don't know your profile or experience yet, so I can only help with companies and job ads. Set up your profile and CV to get answers about you.";

export function SetupNotice() {
  const setup = useQuery<OnboardingStatus, ApiError>({
    queryKey: onboardingKeys.status,
    queryFn: ({ signal }) => fetchOnboarding(signal),
  });
  // Unknown (still loading, or the check failed) is not "incomplete": say nothing.
  if (!setup.data || setup.data.is_ready) return null;
  const fresh = !setup.data.has_profile && !setup.data.has_documents;
  return (
    <div className={classes.setupNotice} role="note" data-testid="chat-setup-notice">
      <IconInfoCircle size={18} aria-hidden="true" className={classes.setupNoticeIcon} />
      <p>{SETUP_NOTICE_TEXT}</p>
      <LinkButton
        href={welcomeHref(setup.data.next_step ?? undefined)}
        variant="default"
        size="compact-sm"
        className={classes.setupNoticeAction}
      >
        {fresh ? "Get started" : "Continue setup"}
      </LinkButton>
    </div>
  );
}
