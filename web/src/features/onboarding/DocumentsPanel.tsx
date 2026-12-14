// What: the knowledge base: add a CV and other documents, follow the indexing, see what is
//       stored, delete a document, and (when the server ships them) add the sample documents.
// Why: uploads are indexed in the background (a run). The run belongs to the subject
//      "documents" on the server, so a reload — or another tab — shows the upload that is
//      already working instead of starting it again. One bad file never hides the good ones:
//      each refused file is listed by name with its reason, under the drop area.
// Used by: WelcomeView.tsx (step 2), src/features/memory/MemoryView.tsx.

"use client";

import { Button, Group, List, Skeleton, Stack, Text, Title } from "@mantine/core";
import { IconFileText, IconTrash } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ConfirmDialog, ErrorAlert, FileDropzone, RunProgress, StatusBadge } from "@/components";
import { useStartRun, useTrackedRun } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { ACCEPT_DOCUMENTS, MAX_DOCUMENT_BYTES, MAX_DOCUMENT_FILES } from "@/lib/files";

import {
  deleteDocument,
  DOCUMENTS_RUN_SUBJECT,
  fetchDocuments,
  fetchIndexStatus,
  onboardingKeys,
  startSampleDocuments,
  startUpload,
  type DocumentItem,
  type DocumentList,
  type IndexStatus,
  type UploadReport,
} from "./api";
import classes from "./welcome.module.css";

const DOC_TYPE_LABELS: Record<string, string> = {
  cv: "CV",
  project: "Project notes",
  brag_doc: "Achievements",
  letter: "Letter",
  certificate: "Certificate",
  other: "Other",
};

const RUN_TITLES: Record<string, string> = {
  ingest_documents: "Reading and indexing your documents",
  demo_documents: "Adding the sample documents",
  demo_persona: "Setting up the sample profile and documents",
};

export function documentTypeLabel(type: string): string {
  return DOC_TYPE_LABELS[type] ?? "Other";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export interface DocumentsPanelProps {
  /** Offer "Add the sample documents" (the server ships sample files). */
  sampleAvailable?: boolean;
  /** Heading level for the "Stored documents" title. */
  headingLevel?: 3 | 4;
}

export function DocumentsPanel({ sampleAvailable = false, headingLevel = 3 }: DocumentsPanelProps) {
  const queryClient = useQueryClient();
  const [toDelete, setToDelete] = useState<DocumentItem | null>(null);

  const documents = useQuery<DocumentList, ApiError>({
    queryKey: onboardingKeys.documents,
    queryFn: ({ signal }) => fetchDocuments(signal),
  });
  const index = useQuery<IndexStatus, ApiError>({
    queryKey: onboardingKeys.index,
    queryFn: ({ signal }) => fetchIndexStatus(signal),
  });

  const refresh = (): void => {
    void queryClient.invalidateQueries({ queryKey: onboardingKeys.documents });
    void queryClient.invalidateQueries({ queryKey: onboardingKeys.index });
    void queryClient.invalidateQueries({ queryKey: onboardingKeys.status });
    void queryClient.invalidateQueries({ queryKey: onboardingKeys.profile });
    void queryClient.invalidateQueries({ queryKey: ["insights", "memory"] });
  };

  const tracked = useTrackedRun<UploadReport>(DOCUMENTS_RUN_SUBJECT, {
    initialRun: index.data?.latest_run,
    onFinished: refresh,
  });
  const upload = useStartRun<File[], UploadReport>({
    start: startUpload,
    onStarted: tracked.track,
  });
  const sample = useStartRun<void, UploadReport>({
    start: (_none, context) => startSampleDocuments(context),
    onStarted: tracked.track,
  });

  const remove = useMutation<void, ApiError, DocumentItem>({
    mutationFn: (document) => deleteDocument(document.id),
    onSuccess: () => {
      setToDelete(null);
      refresh();
    },
  });

  const run = tracked.run;
  const finished = run !== null && !tracked.isActive;
  const report = finished ? run.result : null;
  const added = Object.entries(report?.added ?? {});
  const busy = upload.isStarting || sample.isStarting || tracked.isActive;
  const limits = documents.data?.limits;
  const list = documents.data?.documents ?? [];

  return (
    <Stack gap="md">
      <FileDropzone
        label="Add your CV and documents"
        accept={ACCEPT_DOCUMENTS}
        maxSizeBytes={limits?.max_bytes ?? MAX_DOCUMENT_BYTES}
        maxFiles={limits?.max_files ?? MAX_DOCUMENT_FILES}
        onFiles={(files) => {
          sample.reset();
          upload.start(files);
        }}
        loading={busy}
        fileErrors={report?.errors}
      />
      <Text size="sm" c="dimmed">
        A CV is enough to start. Project notes, a list of achievements or old cover letters give the
        fit analysis more evidence. Uploading a file with the same name replaces the old version.
      </Text>

      {sampleAvailable ? (
        <Group gap="xs" wrap="wrap">
          <Button
            variant="default"
            onClick={() => {
              upload.reset();
              sample.start();
            }}
            loading={sample.isStarting}
            disabled={busy}
          >
            Add the sample documents
          </Button>
          <StatusBadge kind="origin" value="fixture" label="Sample data" />
          <Text size="xs" c="dimmed">
            A CV, project notes and an achievements list of an invented person.
          </Text>
        </Group>
      ) : null}

      <ErrorAlert error={upload.error} title="The upload didn't start" />
      <ErrorAlert error={sample.error} title="The sample documents were not added" />

      <RunProgress
        run={run}
        title={RUN_TITLES[run?.kind ?? ""] ?? "Indexing documents"}
        pollError={tracked.pollError}
        onRetry={run && run.kind !== "ingest_documents" ? () => sample.start() : undefined}
        retrying={sample.isStarting}
        hideWhenSucceeded
        headingLevel={headingLevel}
      >
        {run?.status === "failed" && run.kind === "ingest_documents" ? (
          <Text size="sm">Nothing you added before is lost. Choose the files again to retry.</Text>
        ) : null}
      </RunProgress>

      {run?.status === "succeeded" && added.length > 0 ? (
        <div className={classes.note} role="status" data-testid="upload-result">
          <Text size="sm" fw={600}>
            Last upload{run.finished_at ? ` (${formatDate(run.finished_at)})` : ""}: added{" "}
            {added.length} {added.length === 1 ? "document" : "documents"}
          </Text>
          <List size="sm" spacing={2}>
            {added.map(([name, chunks]) => (
              <List.Item key={name}>
                <span className={classes.fileName}>{name}</span> ({chunks}{" "}
                {chunks === 1 ? "passage" : "passages"})
              </List.Item>
            ))}
          </List>
        </div>
      ) : null}

      <section aria-labelledby="stored-documents-title">
        <Title order={headingLevel} size="h4" id="stored-documents-title" mb="xs">
          Stored documents
        </Title>
        <ErrorAlert
          error={documents.error}
          title="Couldn't load your documents"
          onRetry={() => void documents.refetch()}
          retrying={documents.isFetching}
        />
        {documents.isPending ? (
          <Stack gap="xs" role="status" aria-label="Loading your documents">
            <Skeleton height={44} />
            <Skeleton height={44} />
          </Stack>
        ) : null}
        {documents.data && list.length === 0 ? (
          <Text size="sm" c="dimmed" data-testid="no-documents">
            No documents yet. Until you add one, a job can be saved but not analysed.
          </Text>
        ) : null}
        {list.length > 0 ? (
          <ul className={classes.documents} aria-label="Stored documents">
            {list.map((document) => (
              <li key={document.id} id={`document-${document.id}`} className={classes.document}>
                <IconFileText size={18} aria-hidden="true" className={classes.documentIcon} />
                <div className={classes.documentText}>
                  <span className={classes.fileName}>{document.filename}</span>
                  <span className={classes.documentMeta}>
                    {documentTypeLabel(document.doc_type)} · {document.chunk_count}{" "}
                    {document.chunk_count === 1 ? "passage" : "passages"}
                    {document.uploaded_at ? ` · added ${formatDate(document.uploaded_at)}` : ""}
                  </span>
                </div>
                <Button
                  variant="subtle"
                  color="gray"
                  size="compact-sm"
                  leftSection={<IconTrash size={14} aria-hidden="true" />}
                  onClick={() => {
                    remove.reset();
                    setToDelete(document);
                  }}
                  aria-label={`Delete ${document.filename}`}
                >
                  Delete
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
        {index.data?.in_sync === false ? (
          <Text size="sm" mt="xs" role="status">
            The search index holds {index.data.indexed_chunks ?? 0} of {index.data.chunks} passages.
            Upload the affected files again to index them.
          </Text>
        ) : null}
      </section>

      <ConfirmDialog
        opened={toDelete !== null}
        onClose={() => setToDelete(null)}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
        title="Delete this document?"
        confirmLabel="Delete document"
        danger
        loading={remove.isPending}
        error={remove.error}
      >
        <strong>{toDelete?.filename}</strong> and its indexed passages are removed, so new fit
        analyses and drafts can no longer cite it. You can upload it again later.
      </ConfirmDialog>
    </Stack>
  );
}
