// What: the search form of the Jobs page — role, keywords, places, work mode, seniority,
//       language and posting date.
// Why: every criterion stays editable, also after "Use the example" filled the form. The form
//      holds text as people type it; criteria.ts turns it into the API's shape. Problems are
//      shown under the field they belong to.
// Used by: SearchView.tsx.

"use client";

import { Button, Checkbox, Group, NativeSelect, TextInput, Title } from "@mantine/core";
import { IconSearch } from "@tabler/icons-react";
import { useId, type FormEvent, type Ref } from "react";

import { SENIORITIES, WORK_MODES, type SearchFormErrors, type SearchFormValues } from "./criteria";
import classes from "./discovery.module.css";
import { LANGUAGE_CODES, languageLabel, seniorityLabel, workModeLabel } from "./labels";
import type { Seniority, WorkMode } from "./types";

const POSTED_CHOICES = [1, 3, 7, 14, 30];

export interface SearchFormProps {
  values: SearchFormValues;
  errors: SearchFormErrors;
  onChange: (values: SearchFormValues) => void;
  onSubmit: () => void;
  onUseExample: () => void;
  onClear: () => void;
  /** The example is being fetched. */
  exampleLoading?: boolean;
  /** The start request is in flight. */
  starting?: boolean;
  /** A search is running: the button is disabled until it has finished. */
  searching?: boolean;
  roleRef?: Ref<HTMLInputElement>;
}

export function SearchForm({
  values,
  errors,
  onChange,
  onSubmit,
  onUseExample,
  onClear,
  exampleLoading = false,
  starting = false,
  searching = false,
  roleRef,
}: SearchFormProps) {
  const headingId = useId();
  const set = <K extends keyof SearchFormValues>(key: K, value: SearchFormValues[K]): void =>
    onChange({ ...values, [key]: value });

  const submit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    onSubmit();
  };

  const languages =
    LANGUAGE_CODES.includes(values.language) || values.language === ""
      ? LANGUAGE_CODES
      : [...LANGUAGE_CODES, values.language];
  const postedChoices =
    values.postedWithinDays === "" || POSTED_CHOICES.includes(Number(values.postedWithinDays))
      ? POSTED_CHOICES
      : [...POSTED_CHOICES, Number(values.postedWithinDays)].sort((a, b) => a - b);

  return (
    <form
      className={`${classes.panel} ${classes.form}`}
      onSubmit={submit}
      noValidate
      aria-labelledby={headingId}
      data-testid="search-form"
    >
      <Title order={2} size="h4" id={headingId} className={classes.heading}>
        Search criteria
      </Title>

      <div className={classes.formGrid}>
        <TextInput
          ref={roleRef}
          label="Role or job title"
          description="Every word must be in the job title. A level such as Senior is read as the seniority."
          name="role"
          autoComplete="off"
          value={values.role}
          onChange={(event) => set("role", event.currentTarget.value)}
          error={errors.role}
        />
        <TextInput
          label="Locations"
          description="Separate several places with commas, e.g. Berlin, Hamburg."
          name="locations"
          autoComplete="off"
          value={values.locations}
          onChange={(event) => set("locations", event.currentTarget.value)}
          error={errors.locations}
        />
        <TextInput
          label="Keywords (any of these)"
          description="Comma-separated. At least one must appear in the title, tags or text."
          name="keywords_any"
          autoComplete="off"
          value={values.keywordsAny}
          onChange={(event) => set("keywordsAny", event.currentTarget.value)}
          error={errors.keywordsAny}
        />
        <TextInput
          label="Or remote within"
          description="Also accept remote roles in these countries or regions, e.g. Germany."
          name="remote_in"
          autoComplete="off"
          value={values.remoteIn}
          onChange={(event) => set("remoteIn", event.currentTarget.value)}
          error={errors.remoteIn}
        />
        <TextInput
          label="Keywords (all of these)"
          description="Comma-separated. Every one must appear."
          name="keywords_all"
          autoComplete="off"
          value={values.keywordsAll}
          onChange={(event) => set("keywordsAll", event.currentTarget.value)}
          error={errors.keywordsAll}
        />
        <Checkbox.Group
          label="Work mode"
          description="Tick the ones you accept. None ticked means any."
          value={values.workModes}
          onChange={(modes) => set("workModes", modes as WorkMode[])}
          error={errors.workModes}
        >
          <Group gap="md" mt={6}>
            {WORK_MODES.map((mode) => (
              <Checkbox key={mode} value={mode} label={workModeLabel(mode)} />
            ))}
          </Group>
        </Checkbox.Group>
      </div>

      <div className={classes.formGridThree}>
        <NativeSelect
          label="Seniority"
          name="seniority"
          value={values.seniority}
          onChange={(event) => set("seniority", event.currentTarget.value as Seniority | "")}
          error={errors.seniority}
          data={[
            { value: "", label: "Any level" },
            ...SENIORITIES.map((level) => ({
              value: level,
              label: seniorityLabel(level) ?? level,
            })),
          ]}
        />
        <NativeSelect
          label="Posting language"
          name="language"
          value={values.language}
          onChange={(event) => set("language", event.currentTarget.value)}
          error={errors.language}
          data={[
            { value: "", label: "Any language" },
            ...languages.map((code) => ({ value: code, label: languageLabel(code) ?? code })),
          ]}
        />
        <NativeSelect
          label="Posted within"
          name="posted_within_days"
          value={values.postedWithinDays}
          onChange={(event) => set("postedWithinDays", event.currentTarget.value)}
          error={errors.postedWithinDays}
          data={[
            { value: "", label: "Any time" },
            ...postedChoices.map((days) => ({
              value: String(days),
              label: days === 1 ? "Last 24 hours" : `Last ${days} days`,
            })),
          ]}
        />
      </div>
      <p className={classes.muted}>
        Not every source states the language, the posting date or the work mode. The summary above
        the results names each source that could not apply a filter.
      </p>

      <Checkbox
        label="Keep listings that do not state a filtered detail (they are marked “Not provided”)"
        checked={values.includeUnknown}
        onChange={(event) => set("includeUnknown", event.currentTarget.checked)}
      />
      <Checkbox
        label="Also match my imported alerts and manual entries"
        checked={values.includeSavedListings}
        onChange={(event) => set("includeSavedListings", event.currentTarget.checked)}
      />

      <div className={classes.formActions}>
        <Button
          type="submit"
          leftSection={<IconSearch size={16} aria-hidden="true" />}
          loading={starting}
          disabled={searching}
        >
          Search jobs
        </Button>
        <Button variant="default" onClick={onUseExample} loading={exampleLoading}>
          Use the example
        </Button>
        <Button variant="subtle" onClick={onClear}>
          Clear the form
        </Button>
      </div>
    </form>
  );
}
