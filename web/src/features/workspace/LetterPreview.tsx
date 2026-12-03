// What: the cover letter as the PDF and Word files will lay it out, next to the editor, kept
//       up to date while the user types.
// Why: the user should see what the employer will get without leaving the editor. The layout
//      (sender header from the profile, today's date, the recipient lines) is built by the
//      server, so the preview asks it: POST /jobs/{id}/drafts/preview, which saves nothing.
//        - It asks once the typing pauses (PREVIEW_DEBOUNCE_MS), never on every keystroke.
//        - It asks only when the letter changed: the request is keyed by the letter's fields
//          after the same clean-up a save does, so whitespace or a CV-bullet edit sends nothing,
//          and going back to an earlier text reuses its answer.
//        - An answer that arrives after a newer request started is not shown: each text has
//          its own query, the page only reads the newest one, and the older request is
//          aborted when it is left.
//        - "Refresh the preview" asks at once, also when nothing changed.
//      The preview region is a polite live region: a screen reader hears the paragraph that
//      changed once an update is in, and focus never moves.
// Used by: DraftPanel.

"use client";

import { Button } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { Prose } from "@/components";
import { api, type ApiError, type Schemas } from "@/lib/api";

import { call, workspaceKeys } from "./api";
import classes from "./DraftPanel.module.css";
import { RequestError } from "./parts";
import type { DraftsIn } from "./types";
import workspaceClasses from "./workspace.module.css";

export const PREVIEW_DEBOUNCE_MS = 700;

type CoverLetterIn = DraftsIn["cover_letter"];
type LetterPreviewOut = Schemas["LetterPreview"];

/** `value`, once it has stopped changing for `delay` ms; `flush` takes the current one now. */
function useSettledValue(value: string, delay: number): [string, () => void] {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  const flush = useCallback(() => setSettled(value), [value]);
  return [settled, flush];
}

export function letterPreviewKey(jobId: number, letter: string) {
  return [...workspaceKeys.all(jobId), "letter-preview", letter] as const;
}

export interface LetterPreviewProps {
  jobId: number;
  /** The letter as it is in the editor now (already cleaned up like a save). */
  coverLetter: CoverLetterIn;
}

export function LetterPreview({ jobId, coverLetter }: LetterPreviewProps) {
  const current = JSON.stringify(coverLetter);
  const [requested, flush] = useSettledValue(current, PREVIEW_DEBOUNCE_MS);

  const preview = useQuery<LetterPreviewOut, ApiError>({
    queryKey: letterPreviewKey(jobId, requested),
    queryFn: ({ signal }) =>
      call(() =>
        api.POST("/api/v1/jobs/{job_id}/drafts/preview", {
          params: { path: { job_id: jobId } },
          body: { cover_letter: JSON.parse(requested) as CoverLetterIn },
          signal,
        }),
      ),
    // A text's layout only changes with the profile; a save or a run refreshes the job's
    // queries (this one included), and "Refresh the preview" asks again on demand.
    staleTime: Infinity,
    gcTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
    // While the next text is being laid out, the last one stays on screen.
    placeholderData: keepPreviousData,
  });

  const refresh = (): void => {
    if (current !== requested) flush();
    else void preview.refetch();
  };

  const waiting = current !== requested || preview.isFetching;
  const shown = preview.data;

  return (
    <div className={classes.previewPane} data-testid="letter-preview-pane">
      <div className={classes.previewHeader}>
        <h3 className={workspaceClasses.subheading} id="letter-preview-heading">
          Preview
        </h3>
        <Button variant="default" size="xs" onClick={refresh} loading={preview.isFetching}>
          Refresh the preview
        </Button>
      </div>
      <p className={workspaceClasses.muted} data-testid="letter-preview-state">
        {waiting
          ? "Updating as you type…"
          : "The PDF and Word files look like this. It follows your edits as you type."}
      </p>
      <RequestError error={preview.error} title="Couldn't build the preview" />
      <div
        className={classes.preview}
        data-testid="letter-preview"
        aria-live="polite"
        aria-busy={waiting}
        aria-label="Letter preview"
        role="region"
        tabIndex={0}
      >
        {shown ? (
          <Prose>
            {shown.blocks.map((block, index) => (
              <p
                key={index}
                className={classes.previewBlock}
                data-kind={block.kind}
                data-bold={(shown.bold ?? []).includes(block.kind) ? "true" : undefined}
              >
                {block.text}
              </p>
            ))}
          </Prose>
        ) : preview.isPending ? (
          <p className={workspaceClasses.muted}>Laying out the letter…</p>
        ) : null}
      </div>
    </div>
  );
}
