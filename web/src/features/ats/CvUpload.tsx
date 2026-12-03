// What: the upload area for a CV (PDF or DOCX): sends the file, shows what the server said
//       about a refused file next to the area, and hands the finished review to the caller.
// Why: the browser checks type and size for a fast answer; the server checks the real
//      content (a renamed file, a password, too many pages) and its message names the reason.
//      Both kinds of refusal appear in the same place, per file.

"use client";

import { useState } from "react";

import { ErrorAlert, FileDropzone } from "@/components";
import { ACCEPT_CV, MAX_DOCUMENT_BYTES } from "@/lib/files";

import { useUploadCv } from "./api";
import classes from "./ats.module.css";
import type { CvReview } from "./types";

export interface CvUploadProps {
  /** Visible title of the drop area, e.g. "Upload your CV". */
  label: string;
  /** Called with the review of the uploaded file. */
  onReviewed: (review: CvReview) => void;
  disabled?: boolean;
}

export function CvUpload({ label, onReviewed, disabled = false }: CvUploadProps) {
  const upload = useUploadCv();
  const [fileErrors, setFileErrors] = useState<Record<string, string>>({});
  const [lastFile, setLastFile] = useState<File | null>(null);

  const send = (file: File): void => {
    setFileErrors({});
    setLastFile(file);
    upload.mutate(file, {
      onSuccess: onReviewed,
      onError: (error) => {
        // The server refused this file (wrong type, too large, unreadable): say so beside it.
        if (error.isClientError && !error.isUnauthorized) {
          setFileErrors({ [file.name]: error.message });
        }
      },
    });
  };

  const serverFailure = upload.error && !upload.error.isClientError ? upload.error : null;

  return (
    <div className={classes.uploadBox}>
      <FileDropzone
        label={label}
        accept={ACCEPT_CV}
        maxSizeBytes={MAX_DOCUMENT_BYTES}
        onFiles={(files) => {
          const file = files[0];
          if (file) send(file);
        }}
        fileErrors={fileErrors}
        hint="PDF or DOCX, up to 5 MB and 30 pages. The file is read on this server; no AI model and no outside service is involved."
        loading={upload.isPending}
        disabled={disabled}
      />
      {upload.isPending ? (
        <p className={classes.statusLine} role="status">
          Reading {lastFile?.name ?? "your file"}…
        </p>
      ) : null}
      <ErrorAlert
        error={serverFailure}
        title="The upload didn't work"
        onRetry={() => lastFile && send(lastFile)}
        retrying={upload.isPending}
      />
    </div>
  );
}
