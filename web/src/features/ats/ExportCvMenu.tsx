// What: CV Studio's "Export CV" button with a menu (PDF, Word) and its "Upload CV" button.
// Why: the header is where people look for these. Export works exactly as under Versions:
//      only an approved revision is exported, the export is written and read back by the
//      server, and the file is saved under the name the API gives. Without an approved
//      revision the menu says so and leads to Versions instead of exporting anything.

"use client";

import { Button, FileButton, Menu } from "@mantine/core";
import {
  IconChevronDown,
  IconFileTypeDocx,
  IconFileTypePdf,
  IconUpload,
} from "@tabler/icons-react";

import { ErrorAlert, Icon } from "@/components";
import { ACCEPT_CV } from "@/lib/files";

import { useCvExportReport, useDownloadExport, useExportRevision, useUploadCv } from "./api";
import classes from "./studio.module.css";
import { exportState } from "./model";
import type { CvReview, CvRevisionSummary, FileType } from "./types";

const FILE_LABEL: Record<FileType, string> = { pdf: "PDF", docx: "Word (.docx)" };

export interface ExportCvMenuProps {
  review: CvReview;
  revisions: readonly CvRevisionSummary[];
  onOpenVersions: () => void;
}

export function ExportCvMenu({ review, revisions, onOpenVersions }: ExportCvMenuProps) {
  const state = exportState(revisions, review.document);
  const revision = state.toExport;
  const exporter = useExportRevision(review.document.id);
  const download = useDownloadExport();
  const stored = useCvExportReport(state.approved?.id ?? null, state.hasExport);
  const busy = exporter.isPending || download.isPending;

  const exportAs = async (fileType: FileType): Promise<void> => {
    if (!revision) return;
    exporter.reset();
    download.reset();
    let report =
      exporter.data?.revision_id === revision.id
        ? exporter.data
        : stored.data?.revision_id === revision.id
          ? stored.data
          : undefined;
    if (!report?.files.some((file) => file.file_type === fileType)) {
      report = await exporter.mutateAsync(revision.id).catch(() => undefined);
    }
    const file = report?.files.find((item) => item.file_type === fileType);
    if (file) download.mutate({ revisionId: revision.id, file });
  };

  const error = exporter.error ?? download.error;
  return (
    <>
      <Menu position="bottom-end" width={260}>
        <Menu.Target>
          <Button
            rightSection={<Icon icon={IconChevronDown} size={16} />}
            loading={busy}
            aria-describedby={revision ? undefined : "cv-export-unavailable"}
          >
            Export CV
          </Button>
        </Menu.Target>
        <Menu.Dropdown>
          {revision ? (
            <>
              <Menu.Label>
                Approved revision {revision.number}
                {state.stage === "approved_older" ? " (older than the current one)" : ""}
              </Menu.Label>
              {(["pdf", "docx"] as const).map((fileType) => (
                <Menu.Item
                  key={fileType}
                  leftSection={
                    <Icon
                      icon={fileType === "pdf" ? IconFileTypePdf : IconFileTypeDocx}
                      size={16}
                    />
                  }
                  onClick={() => void exportAs(fileType)}
                >
                  {FILE_LABEL[fileType]}
                </Menu.Item>
              ))}
            </>
          ) : (
            <>
              <Menu.Label id="cv-export-unavailable" className={classes.menuNote}>
                Nothing is exported without your approval. Approve a revision first.
              </Menu.Label>
              <Menu.Item onClick={onOpenVersions}>Open Versions to approve</Menu.Item>
            </>
          )}
        </Menu.Dropdown>
      </Menu>
      {error ? (
        <div className={classes.headerError}>
          <ErrorAlert
            error={error}
            title={
              error.code === "revision_not_approved"
                ? "This revision is not approved"
                : "The export didn't work"
            }
          />
        </div>
      ) : null}
    </>
  );
}

export interface UploadCvButtonProps {
  onReviewed: (review: CvReview) => void;
}

/** "Upload CV": picks a file and opens its review. Refusals are shown under the header. */
export function UploadCvButton({ onReviewed }: UploadCvButtonProps) {
  const upload = useUploadCv();
  return (
    <>
      <FileButton
        accept={Object.entries(ACCEPT_CV)
          .flatMap(([mime, extensions]) => [mime, ...extensions])
          .join(",")}
        onChange={(file) => {
          if (file) upload.mutate(file, { onSuccess: onReviewed });
        }}
      >
        {(props) => (
          <Button
            {...props}
            variant="default"
            leftSection={<Icon icon={IconUpload} size={16} />}
            loading={upload.isPending}
          >
            Upload CV
          </Button>
        )}
      </FileButton>
      {upload.error ? (
        <div className={classes.headerError}>
          <ErrorAlert error={upload.error} title="The upload didn't work" />
        </div>
      ) : null}
    </>
  );
}
