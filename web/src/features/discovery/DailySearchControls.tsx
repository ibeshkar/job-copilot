// What: the "Check daily" part of one saved search in the Saved searches panel: the switch, the
//       local time of day, when it last ran and how many new jobs it found, the next run, and
//       "Run now".
// Why: a saved search can bring new jobs every morning without the user pressing Search. The
//      server keeps the schedule (it runs after a restart, once a day, in the user's timezone);
//      this only switches it and shows what happened. "Run now" is a background run like a
//      search: it searches the sources again with the saved criteria and moves nothing in the
//      schedule.
// Used by: SavedSearchesMenu.tsx.

"use client";

import { Button, Switch } from "@mantine/core";
import { TimeInput } from "@mantine/dates";
import { IconPlayerPlay } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { ErrorAlert, Icon } from "@/components";
import { useStartRun, useTrackedRun } from "@/hooks";

import {
  discoveryKeys,
  runNowSubject,
  startRunNow,
  useDailyMutations,
  type RunNowAnswer,
} from "./api";
import { formatRunTime, newJobsLabel } from "./labels";
import { useNow } from "./useNow";
import classes from "./savedSearches.module.css";
import type { SearchSummary } from "./types";

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

export interface DailySearchControlsProps {
  search: SearchSummary;
  title: string;
  /** How many of the user's searches are checked daily now. */
  dailyCount: number;
  /** For tests: "now" in milliseconds. */
  nowMs?: number;
}

export function DailySearchControls({
  search,
  title,
  dailyCount,
  nowMs,
}: DailySearchControlsProps) {
  const queryClient = useQueryClient();
  const hintId = useId();
  const { setDaily } = useDailyMutations();
  const [time, setTime] = useState(search.daily_time);
  const tracked = useTrackedRun<RunNowAnswer>(runNowSubject(search.id));
  const starter = useStartRun<void, RunNowAnswer>({
    start: (_variables, context) => startRunNow(search.id, context.headers),
    onStarted: tracked.track,
  });
  const handled = useRef<string | null>(null);

  // A finished "Run now": the list (new count, last run) and the search's results changed.
  const finished = tracked.run?.status === "succeeded" ? tracked.run.id : null;
  useEffect(() => {
    if (finished === null || handled.current === finished) return;
    handled.current = finished;
    void queryClient.invalidateQueries({ queryKey: discoveryKeys.searches });
    void queryClient.invalidateQueries({ queryKey: ["discovery", "searches", search.id] });
  }, [finished, queryClient, search.id]);

  const atLimit = !search.daily_enabled && dailyCount >= search.daily_limit;
  const last = search.runs?.[0] ?? null;
  const clock = useNow(60_000);
  const now = nowMs ?? clock;
  const running = starter.isStarting || tracked.isActive;
  const result = tracked.run?.status === "succeeded" ? tracked.run.result : null;

  const commitTime = (): void => {
    if (!TIME.test(time) || time === search.daily_time) return;
    setDaily.mutate({ searchId: search.id, enabled: search.daily_enabled, dailyTime: time });
  };

  return (
    <div className={classes.daily} data-testid="daily-controls">
      <div className={classes.dailyLine}>
        <Switch
          label="Check daily"
          checked={search.daily_enabled}
          disabled={atLimit || setDaily.isPending}
          aria-describedby={hintId}
          onChange={(event) =>
            setDaily.mutate({
              searchId: search.id,
              enabled: event.currentTarget.checked,
              dailyTime: TIME.test(time) ? time : undefined,
            })
          }
        />
        <TimeInput
          aria-label={`Time to check ${title} each day`}
          value={time}
          onChange={(event) => setTime(event.currentTarget.value)}
          onBlur={commitTime}
          onKeyDown={(event) => {
            if (event.key === "Enter") commitTime();
          }}
          size="xs"
          className={classes.time}
          disabled={!search.daily_enabled}
        />
        <Button
          variant="subtle"
          size="compact-sm"
          leftSection={<Icon icon={IconPlayerPlay} size={16} />}
          loading={running}
          aria-label={`Run ${title} now`}
          onClick={() => starter.start()}
        >
          Run now
        </Button>
      </div>
      <p className={classes.meta} id={hintId}>
        {atLimit
          ? `At most ${search.daily_limit} searches can be checked daily. Switch one off first.`
          : search.daily_enabled && search.next_run_at
            ? `Next check ${formatRunTime(search.next_run_at, search.timezone, now)} (${search.timezone}).`
            : "Checks the sources once a day at this time and marks new jobs."}
      </p>
      {last ? (
        <p className={classes.meta} data-testid="last-run">
          Last run {formatRunTime(last.at, search.timezone, now)}
          {last.status === "failed" ? " · failed" : ` · ${newJobsLabel(last.new)}`}
          {search.unseen_count > 0 ? (
            <span className={classes.newCount} data-numeric>
              {search.unseen_count} new
            </span>
          ) : null}
        </p>
      ) : null}
      {result && !result.ran ? (
        <p className={classes.meta} role="status">
          This search is already running. Its results appear when it finishes.
        </p>
      ) : null}
      <ErrorAlert error={setDaily.error ?? starter.error} title="Couldn't change the daily check" />
      {tracked.run?.status === "failed" ? (
        <p className={classes.meta} role="alert">
          The run failed: {tracked.run.error_message ?? "try again later."}
        </p>
      ) : null}
    </div>
  );
}
