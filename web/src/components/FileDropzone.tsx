// What: a drop area for uploads with an accept list, a size limit and one message per file
//       that was refused.
// Why: wraps @mantine/dropzone so every upload in the app explains its limits before the
//      user picks a file and names the exact file and reason when something is refused —
//      both for the browser-side check and for errors the server reports per file.
//      Keyboard: the area is a button (Enter/Space opens the file picker).

"use client";

import { Button } from "@mantine/core";
import { Dropzone, type FileRejection } from "@mantine/dropzone";
import { IconUpload } from "@tabler/icons-react";
import { useId, useRef, useState } from "react";

import {
  describeLimits,
  rejectionMessage,
  type AcceptMap,
  type FileProblem,
  type UploadLimits,
} from "@/lib/files";

import classes from "./FileDropzone.module.css";

export interface FileDropzoneProps {
  /** Visible title and accessible name, e.g. "Add your CV". */
  label: string;
  /** Allowed types, e.g. `ACCEPT_CV` from "@/lib/files". */
  accept: AcceptMap;
  /** Largest allowed file in bytes, e.g. `MAX_DOCUMENT_BYTES`. */
  maxSizeBytes: number;
  /** How many files may be added at once. Default 1. */
  maxFiles?: number;
  /** Called with the files that passed the browser-side check (never an empty list). */
  onFiles: (files: File[]) => void;
  /** Errors the server reported per file name (e.g. `IngestReport.errors`). */
  fileErrors?: Record<string, string>;
  /** Replaces the generated "PDF or DOCX, up to 5 MB." line. */
  hint?: string;
  /** Text of the picker button. Default "Choose file" / "Choose files". */
  buttonLabel?: string;
  disabled?: boolean;
  /** True while the upload runs. */
  loading?: boolean;
}

function problemsFrom(rejections: FileRejection[], limits: UploadLimits): FileProblem[] {
  return rejections.map(({ file, errors }) => ({
    name: file.name,
    message: rejectionMessage(errors[0]?.code ?? "", limits),
  }));
}

export function FileDropzone({
  label,
  accept,
  maxSizeBytes,
  maxFiles = 1,
  onFiles,
  fileErrors = {},
  hint,
  buttonLabel,
  disabled = false,
  loading = false,
}: FileDropzoneProps) {
  const openRef = useRef<() => void>(null);
  const hintId = useId();
  const [rejected, setRejected] = useState<FileProblem[]>([]);
  const limits: UploadLimits = { accept, maxSizeBytes, maxFiles };
  const multiple = maxFiles > 1;

  const problems: FileProblem[] = [
    ...rejected,
    ...Object.entries(fileErrors).map(([name, message]) => ({ name, message })),
  ];

  return (
    <div className={classes.root}>
      <Dropzone
        className={classes.zone}
        openRef={openRef}
        accept={accept}
        maxSize={maxSizeBytes}
        maxFiles={maxFiles}
        multiple={multiple}
        disabled={disabled}
        loading={loading}
        onDrop={(files) => {
          setRejected([]);
          if (files.length > 0) onFiles(files);
        }}
        onReject={(rejections) => setRejected(problemsFrom(rejections, limits))}
        aria-label={label}
        aria-describedby={hintId}
        inputProps={{ "aria-label": label }}
      >
        <div className={classes.inner}>
          <IconUpload size={22} aria-hidden="true" />
          <p className={classes.title}>{label}</p>
          <p className={classes.hint} id={hintId}>
            Drop {multiple ? "files" : "a file"} here or choose from your device.{" "}
            {hint ?? describeLimits(limits)}
          </p>
        </div>
      </Dropzone>
      <div>
        <Button
          variant="default"
          onClick={() => openRef.current?.()}
          disabled={disabled || loading}
        >
          {buttonLabel ?? (multiple ? "Choose files" : "Choose file")}
        </Button>
      </div>
      {problems.length > 0 ? (
        <ul className={classes.problems} role="alert" aria-label="Files that were not added">
          {problems.map((problem, index) => (
            <li key={`${problem.name}-${index}`}>
              <span className={classes.fileName}>{problem.name}</span>: {problem.message}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
