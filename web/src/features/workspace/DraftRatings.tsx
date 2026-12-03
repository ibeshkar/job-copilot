// What: thumbs up / thumbs down (with a comment) for the cover letter and the CV bullets of
//       one revision.
// Why: feedback is only useful when it names the exact text it is about, so a rating is saved
//      with the revision on screen (which records the model and prompts that produced it).
//      A thumbs down asks for a short reason; repeated reasons can become a style rule, which
//      the page then reports.
// Used by: DraftPanel.

"use client";

import { ActionIcon, Button, Textarea } from "@mantine/core";
import { IconThumbDown, IconThumbUp } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorAlert } from "@/components";
import { api, type ApiError, type RunOut, type Schemas } from "@/lib/api";

import { call, useRatingsQuery, workspaceKeys } from "./api";
import draft from "./DraftPanel.module.css";
import type { Rating } from "./types";
import classes from "./workspace.module.css";

type Target = Schemas["RatingRequest"]["target"];

export interface DraftRatingsProps {
  jobId: number;
  revisionId: string;
  version: number;
  /** A style-learning run started by a rating. */
  onLearnRun?: (run: RunOut) => void;
}

const TARGETS: { target: Target; label: string }[] = [
  { target: "letter", label: "Cover letter" },
  { target: "bullets", label: "CV bullets" },
];

export function DraftRatings({ jobId, revisionId, version, onLearnRun }: DraftRatingsProps) {
  const queryClient = useQueryClient();
  const ratings = useRatingsQuery(jobId);
  const [commentFor, setCommentFor] = useState<Target | null>(null);
  const [comment, setComment] = useState("");

  const rate = useMutation<
    Schemas["RatingSaved"],
    ApiError,
    { target: Target; rating: 1 | -1; comment: string }
  >({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/drafts/{revision_id}/ratings", {
          params: { path: { job_id: jobId, revision_id: revisionId } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      setCommentFor(null);
      setComment("");
      if (saved.learn_run) onLearnRun?.(saved.learn_run);
      void queryClient.invalidateQueries({ queryKey: workspaceKeys.ratings(jobId) });
    },
  });

  // The API lists ratings newest first: the first one for this revision and target counts.
  const latest = (target: Target): Rating | undefined =>
    (ratings.data ?? []).find((r) => r.revision_id === revisionId && r.target === target);

  return (
    <section className={classes.cardStack} aria-labelledby="ratings-heading">
      <h3 className={classes.subheading} id="ratings-heading">
        Rate revision {version}
      </h3>
      <p className={classes.muted}>
        Your rating is saved with revision {version}, so it is clear which text it is about.
      </p>
      <ul className={classes.plainList}>
        {TARGETS.map(({ target, label }) => {
          const saved = latest(target);
          return (
            <li key={target} className={draft.rating} data-target={target}>
              <span className={draft.ratingLabel}>{label}</span>
              <ActionIcon
                variant={saved?.rating === 1 ? "filled" : "default"}
                aria-label={`${label}: good`}
                aria-pressed={saved?.rating === 1}
                onClick={() => rate.mutate({ target, rating: 1, comment: "" })}
                disabled={rate.isPending}
              >
                <IconThumbUp size={16} aria-hidden="true" />
              </ActionIcon>
              <ActionIcon
                variant={saved?.rating === -1 ? "filled" : "default"}
                aria-label={`${label}: not good`}
                aria-pressed={saved?.rating === -1}
                aria-expanded={commentFor === target}
                onClick={() => {
                  setCommentFor(commentFor === target ? null : target);
                  setComment("");
                }}
                disabled={rate.isPending}
              >
                <IconThumbDown size={16} aria-hidden="true" />
              </ActionIcon>
              {saved ? (
                <span className={classes.muted} role="status">
                  {saved.rating === 1 ? "Rated good." : "Rated not good."}
                  {saved.comment ? ` “${saved.comment}”` : ""}
                </span>
              ) : null}
              {commentFor === target ? (
                <div className={draft.ratingComment}>
                  <Textarea
                    label={`What is wrong with the ${label.toLowerCase()}? (optional)`}
                    description="A reason that comes up more than once becomes a style rule for your future drafts."
                    value={comment}
                    onChange={(event) => setComment(event.currentTarget.value)}
                    autosize
                    minRows={2}
                    maxRows={5}
                    error={rate.error?.fields.comment}
                  />
                  <div className={classes.actions}>
                    <Button
                      variant="default"
                      size="xs"
                      loading={rate.isPending}
                      onClick={() => rate.mutate({ target, rating: -1, comment })}
                    >
                      Send feedback
                    </Button>
                  </div>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      <ErrorAlert error={rate.error} title="Couldn't save your rating" hideFields />
      <ErrorAlert
        error={ratings.error}
        title="Couldn't load your ratings"
        onRetry={() => void ratings.refetch()}
        retrying={ratings.isFetching}
      />
    </section>
  );
}
