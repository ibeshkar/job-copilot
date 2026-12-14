// What: test data for the Overview page: counts, feed items and the onboarding answer.
// Used by: src/features/overview/*.test.ts(x).

import type { Schemas } from "@/lib/api";

import type { ActivityItem, Overview } from "./api";

export const NOW = new Date("2026-12-14T09:30:00");

export function at(dayOffset: number, hours = 10, minutes = 0): string {
  const date = new Date(NOW);
  date.setDate(date.getDate() + dayOffset);
  date.setHours(hours, minutes, 0, 0);
  return date.toISOString();
}

const JOB = {
  id: 3,
  title: "Android Engineer",
  company: "Nordlicht Robotics",
  company_domain: "nordlicht.example",
  status: "applied",
};

export function makeItem(overrides: Partial<ActivityItem> = {}): ActivityItem {
  return {
    id: "move-1",
    kind: "stage_move",
    at: at(0, 8),
    title: "Android Engineer · Nordlicht Robotics",
    job: JOB,
    event_id: 1,
    from_status: "saved",
    to_status: "applied",
    source: "manual",
    reason: "",
    undone: false,
    can_undo: true,
    review_id: null,
    evidence_id: null,
    company: null,
    run_kind: null,
    error_message: null,
    detail: "",
    ...overrides,
  };
}

export function makeAction(
  id: number,
  title: string,
  when: string,
  status = "applied",
  timed = true,
): ActivityItem {
  return makeItem({
    id: `action-${id}`,
    kind: "next_action",
    at: when,
    title,
    job: { ...JOB, id, status },
    event_id: null,
    from_status: null,
    to_status: null,
    source: null,
    can_undo: false,
    detail: timed ? "timed" : "day",
  });
}

export function makeOverview(overrides: Partial<Overview> = {}): Overview {
  return {
    stages: [
      { status: "saved", label: "Saved", count: 2 },
      { status: "applied", label: "Applied", count: 3 },
      { status: "interview", label: "Interview", count: 1 },
      { status: "offer", label: "Offer", count: 0 },
      { status: "rejected", label: "Rejected", count: 1 },
    ],
    total: 7,
    interviews_next_7_days: 1,
    gmail_reviews_open: 1,
    waiting_for_you: 0,
    next_actions_due: 1,
    failed_runs: 0,
    saved_searches: [],
    new_jobs_today: 0,
    new_jobs_search_id: null,
    ...overrides,
  };
}

export function makeOnboarding(
  overrides: Partial<Schemas["OnboardingStatus"]> = {},
): Schemas["OnboardingStatus"] {
  return {
    chunk_count: 4,
    demo_available: true,
    document_count: 1,
    has_documents: true,
    has_preferences: true,
    has_profile: true,
    is_ready: true,
    message: "",
    next_step: null,
    steps: [],
    ...overrides,
  } as Schemas["OnboardingStatus"];
}
