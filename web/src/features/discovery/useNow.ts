// What: the current time as state, refreshed on an interval.
// Why: "can be retried after 14:32" must flip to "can be retried now" without a reload, and
//      reading the clock during render would make components impure.

"use client";

import { useEffect, useState } from "react";

export function useNow(intervalMs = 30_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}
