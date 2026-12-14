// What: the header bell's reads and write: GET /notifications (the newest items and the
//       unread count) and POST /notifications/seen (opening the bell marks them read).
// Why: notifications are derived on the server from stored data for the signed-in user
//      (app/services/notifications.py); the only stored value is when the bell was last opened.
// Used by: src/features/notifications/NotificationBell.tsx.

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";

export type NotificationFeed = Schemas["NotificationsOut"];
export type NotificationItem = Schemas["NotificationOut"];

export const NOTIFICATION_LIMIT = 20;

export const notificationKeys = {
  all: ["notifications"] as const,
  feed: ["notifications", "feed"] as const,
};

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchNotifications(signal?: AbortSignal): Promise<NotificationFeed> {
  return call(async () =>
    unwrap(
      await api.GET("/api/v1/notifications", {
        params: { query: { limit: NOTIFICATION_LIMIT } },
        signal,
      }),
    ),
  );
}

/** Everything up to `until` (the newest item shown) counts as seen. */
export function markNotificationsSeen(until: string | null): Promise<Schemas["MarkSeenOut"]> {
  return call(async () =>
    unwrap(await api.POST("/api/v1/notifications/seen", { body: { until } })),
  );
}
