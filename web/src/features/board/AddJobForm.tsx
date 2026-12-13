// What: the add-job form: paste the posting's text, or give a link to it.
// Why: this is the first real action of the product, so it says what each choice means.
//      Adding a job never calls a model and never downloads anything; with a link the posting
//      is downloaded once, later, when the user starts the analysis on the job's page.
//      Unsent text survives a refresh (useDraftAutosave) and is removed once the job exists.
// Used by: AddJobModal.tsx (the board) and the last step of /welcome.

"use client";

import {
  Button,
  Group,
  NativeSelect,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent, type ReactNode } from "react";

import { ErrorAlert, StatusBadge } from "@/components";
import { draftKey, useDraftAutosave, useUser } from "@/hooks";
import type { ApiError } from "@/lib/api";
import { BOARD_STAGES, isBoardStage, type BoardStage } from "@/theme";

import {
  addJobRequest,
  appliedDateField,
  EMPTY_ADD_JOB,
  JOB_TEXT_MAX_CHARS,
  JOB_TEXT_MIN_CHARS,
  mapAddJobError,
  todayValue,
  validateAddJob,
  type AddJobErrors,
  type AddJobMode,
  type AddJobValues,
} from "./add-job";
import { boardKeys, createJob, fetchSampleJobs, type JobDetail, type SampleJob } from "./api";
import { stageLabel } from "./board-model";
import classes from "./board.module.css";

export interface AddJobFormProps {
  /** Called with the new job once it is saved. */
  onCreated: (job: JobDetail) => void;
  submitLabel?: string;
  /** Shown beside the submit button, e.g. a Cancel button. */
  secondaryAction?: ReactNode;
  /** Where the unsent text is kept, e.g. "board:add-job". */
  draftResource: string;
  /**
   * Offer a starting stage (the board). Undefined: the job always starts in Saved (/welcome).
   * Applied, Interview and Offer then ask for the date the user applied.
   */
  initialStage?: BoardStage;
}

const NO_SAMPLE = "";

export function AddJobForm({
  onCreated,
  submitLabel = "Add job",
  secondaryAction,
  draftResource,
  initialStage,
}: AddJobFormProps) {
  const user = useUser();
  const queryClient = useQueryClient();
  const withStage = initialStage !== undefined;
  const startStage = initialStage ?? "saved";
  const [values, setValues] = useState<AddJobValues>({ ...EMPTY_ADD_JOB, stage: startStage });
  const [errors, setErrors] = useState<AddJobErrors>({});
  const [sample, setSample] = useState(NO_SAMPLE);
  const [generalError, setGeneralError] = useState<ApiError | null>(null);
  const modeLabelId = useId();

  const draft = useDraftAutosave<AddJobValues>(
    draftKey({ userId: user.id, resource: draftResource, revision: "new" }),
    values,
    // A restored draft keeps its text; the stage is the one this form was opened with.
    { onRestore: (stored) => setValues({ ...EMPTY_ADD_JOB, ...stored, stage: startStage }) },
  );

  const samples = useQuery<SampleJob[], ApiError>({
    queryKey: boardKeys.samples,
    queryFn: ({ signal }) => fetchSampleJobs(signal),
    staleTime: Infinity,
  });

  const create = useMutation<JobDetail, ApiError, AddJobValues>({
    mutationFn: (current) => createJob(addJobRequest(current)),
    onSuccess: async (job) => {
      draft.clear();
      await queryClient.invalidateQueries({ queryKey: boardKeys.board });
      onCreated(job);
    },
    onError: (error, current) => {
      const mapped = mapAddJobError(error, current.mode);
      setErrors(mapped.fields);
      setGeneralError(mapped.general);
    },
  });

  const change = (patch: Partial<AddJobValues>): void => {
    setValues((current) => ({ ...current, ...patch }));
    const cleared = { ...errors };
    for (const key of Object.keys(patch)) delete cleared[key as keyof AddJobErrors];
    setErrors(cleared);
  };

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (create.isPending) return;
    const problems = validateAddJob(values);
    setErrors(problems);
    setGeneralError(null);
    if (Object.keys(problems).length > 0) return;
    create.mutate(values);
  };

  const sampleOptions = [
    { value: NO_SAMPLE, label: "No sample" },
    ...(samples.data ?? []).map((item, index) => ({ value: String(index), label: item.label })),
  ];
  const usingSample = sample !== NO_SAMPLE;
  const dateRule = appliedDateField(values.stage);
  const length = values.text.trim().length;

  return (
    <form onSubmit={submit} noValidate aria-label="Add a job">
      <Stack gap="md">
        <div>
          <Text id={modeLabelId} size="sm" fw={500} mb={4}>
            How do you want to add it?
          </Text>
          <SegmentedControl
            aria-labelledby={modeLabelId}
            value={values.mode}
            onChange={(mode) => change({ mode: mode as AddJobMode })}
            data={[
              { value: "text", label: "Paste the posting text" },
              { value: "link", label: "Use a link" },
            ]}
            className={classes.modeSwitch}
          />
        </div>

        {values.mode === "text" ? (
          <>
            {samples.data && samples.data.length > 0 ? (
              <Group gap="xs" align="flex-end" wrap="wrap">
                <NativeSelect
                  label="Try a sample posting"
                  description="Built-in example postings. Choosing one fills in the text below."
                  data={sampleOptions}
                  value={sample}
                  onChange={(event) => {
                    const picked = event.currentTarget.value;
                    setSample(picked);
                    const item = samples.data?.[Number(picked)];
                    if (picked !== NO_SAMPLE && item) change({ text: item.text });
                  }}
                  className={classes.grow}
                />
                {usingSample ? (
                  <StatusBadge kind="origin" value="fixture" label="Sample data" />
                ) : null}
              </Group>
            ) : null}
            <Textarea
              label="Job posting text"
              description={`Copy the whole posting from the employer's page: title, tasks and requirements. ${JOB_TEXT_MIN_CHARS} to ${JOB_TEXT_MAX_CHARS.toLocaleString("en")} characters. Nothing is downloaded.`}
              value={values.text}
              onChange={(event) => {
                setSample(NO_SAMPLE);
                change({ text: event.currentTarget.value });
              }}
              error={errors.text}
              autosize
              minRows={8}
              maxRows={16}
              required
              spellCheck={false}
            />
            <Text size="xs" c="dimmed" role="status" data-numeric>
              {length.toLocaleString("en")} characters
              {draft.hasDraft ? " · kept in this browser until you add the job" : ""}
            </Text>
            <TextInput
              label="Link to the posting (optional)"
              description="Kept on the card so you can open the posting again. It is never downloaded."
              type="url"
              inputMode="url"
              autoCapitalize="none"
              spellCheck={false}
              value={values.url}
              onChange={(event) => change({ url: event.currentTarget.value })}
              error={errors.url}
            />
          </>
        ) : (
          <TextInput
            label="Link to the job posting"
            description="Nothing is downloaded now. The posting is downloaded once, from exactly this address, when you start the analysis on the job's page. Many job sites block that; if it fails, paste the text instead."
            type="url"
            inputMode="url"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="https://"
            value={values.url}
            onChange={(event) => change({ url: event.currentTarget.value })}
            error={errors.url}
            required
          />
        )}

        <SimpleGrid cols={{ base: 1, xs: 2 }} spacing="md">
          <TextInput
            label="Role (optional)"
            description="The analysis fills this in if you leave it empty."
            value={values.title}
            onChange={(event) => change({ title: event.currentTarget.value })}
            error={errors.title}
          />
          <TextInput
            label="Employer (optional)"
            value={values.company}
            onChange={(event) => change({ company: event.currentTarget.value })}
            error={errors.company}
          />
        </SimpleGrid>

        {withStage ? (
          <SimpleGrid cols={{ base: 1, xs: 2 }} spacing="md">
            <NativeSelect
              label="Stage"
              description="The column the application starts in."
              data={BOARD_STAGES.map((stage) => ({ value: stage, label: stageLabel(stage) }))}
              value={values.stage}
              onChange={(event) => {
                const picked = event.currentTarget.value;
                if (isBoardStage(picked)) change({ stage: picked });
              }}
              error={errors.stage}
            />
            {dateRule !== "hidden" ? (
              <TextInput
                type="date"
                label="Date you applied"
                description={
                  dateRule === "required"
                    ? "The day you sent the application."
                    : "Optional: the day you sent the application."
                }
                max={todayValue()}
                value={values.appliedAt}
                onChange={(event) => change({ appliedAt: event.currentTarget.value })}
                error={errors.applied_at}
                required={dateRule === "required"}
              />
            ) : null}
          </SimpleGrid>
        ) : null}

        <ErrorAlert error={generalError} title="Couldn't add the job" />

        <Text size="sm" c="dimmed">
          What happens next: the job is saved to your board
          {values.stage !== "saved" ? ` in ${stageLabel(values.stage)}` : ""} and its page opens.
          There you start the fit analysis, which compares the posting with your documents.
        </Text>

        <Group justify="flex-end" gap="xs">
          {secondaryAction}
          <Button type="submit" loading={create.isPending}>
            {submitLabel}
          </Button>
        </Group>
      </Stack>
    </form>
  );
}
