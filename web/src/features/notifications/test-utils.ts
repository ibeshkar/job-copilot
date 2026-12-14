// What: test data for the header bell.
// Used by: src/features/notifications/*.test.ts(x).

import { at } from "../overview/test-utils";
import type { NotificationFeed, NotificationItem } from "./api";

const JOB = {
  id: 3,
  title: "Android Engineer",
  company: "Nordlicht Robotics",
  company_domain: null,
  status: "interview",
};

export function makeNotification(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: "move-1",
    kind: "stage_move",
    at: at(0, 8),
    title: "Android Engineer · Nordlicht Robotics",
    unread: true,
    job: JOB,
    company: null,
    from_status: "applied",
    to_status: "interview",
    source: "gmail",
    review_id: null,
    evidence_id: null,
    due_at: null,
    timed: false,
    run_kind: null,
    error_message: null,
    search_id: null,
    new_count: 0,
    ...overrides,
  };
}

export function makeFeed(items: NotificationItem[], unread?: number): NotificationFeed {
  return {
    items,
    unread_count: unread ?? items.filter((item) => item.unread).length,
    seen_at: null,
  };
}
