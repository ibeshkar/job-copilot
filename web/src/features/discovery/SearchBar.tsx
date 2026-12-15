// What: the Find jobs search bar — role or keywords, location and Search in one row — and the
//       filter menus under it: Remote & hybrid, Experience, Date posted, All sources (with a
//       count per source) and More filters (keywords, language, "keep listings that do not
//       say", imported alerts, the example search).
// Why: one obvious place to type, with every criterion of the search still reachable. The
//      criteria menus change the search on the server, so they apply when their panel closes
//      (one search per change, not one per tick); "All sources" only narrows the results
//      already found, so it applies at once and never searches again.
// Used by: SearchView.tsx.

"use client";

import { Button, Checkbox, NativeSelect, Radio, TextInput, VisuallyHidden } from "@mantine/core";
import {
  IconAdjustmentsHorizontal,
  IconBriefcase,
  IconCalendar,
  IconDeviceLaptop,
  IconMapPin,
  IconSearch,
  IconSparkles,
  IconStack2,
} from "@tabler/icons-react";
import { useId, type FormEvent, type Ref } from "react";

import { FilterMenu, Icon } from "@/components";

import { SENIORITIES, WORK_MODES, type SearchFormErrors, type SearchFormValues } from "./criteria";
import { LANGUAGE_CODES, languageLabel, seniorityLabel, workModeLabel } from "./labels";
import classes from "./results.module.css";
import type { Seniority, WorkMode } from "./types";

const POSTED_CHOICES = [1, 3, 7, 14, 30];

export interface SourceChoice {
  /** The provider id ("arbeitnow", "linkedin", …). */
  value: string;
  label: string;
  count: number;
}

export interface SearchBarProps {
  values: SearchFormValues;
  errors: SearchFormErrors;
  onChange: (values: SearchFormValues) => void;
  onSubmit: () => void;
  /** A criteria menu closed: search again if the criteria changed. */
  onFiltersClosed: () => void;
  onUseExample: () => void;
  onClear: () => void;
  exampleLoading?: boolean;
  starting?: boolean;
  searching?: boolean;
  roleRef?: Ref<HTMLInputElement>;
  /** Sources of the results shown, with counts; empty before the first search. */
  sources: readonly SourceChoice[];
  /** Providers hidden from the results ("All sources" when empty). */
  hiddenSources: readonly string[];
  onHiddenSourcesChange: (hidden: string[]) => void;
  /**
   * A saved search is on screen: how many of its results are New. The "New" chip shows only
   * then; pressing it lists the new results only.
   */
  newCount?: number | null;
  newOnly?: boolean;
  onNewOnlyChange?: (newOnly: boolean) => void;
}

function postedLabel(days: number): string {
  return days === 1 ? "Last 24 hours" : `Last ${days} days`;
}

export function SearchBar({
  values,
  errors,
  onChange,
  onSubmit,
  onFiltersClosed,
  onUseExample,
  onClear,
  exampleLoading = false,
  starting = false,
  searching = false,
  roleRef,
  sources,
  hiddenSources,
  onHiddenSourcesChange,
  newCount = null,
  newOnly = false,
  onNewOnlyChange,
}: SearchBarProps) {
  const formId = useId();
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

  const moreCount =
    (values.keywordsAny.trim() ? 1 : 0) +
    (values.keywordsAll.trim() ? 1 : 0) +
    (values.remoteIn.trim() ? 1 : 0) +
    (values.language ? 1 : 0) +
    (values.includeUnknown ? 0 : 1) +
    (values.includeSavedListings ? 0 : 1);
  const moreErrors = ["keywordsAny", "keywordsAll", "language"].filter(
    (key) => errors[key as keyof SearchFormErrors],
  ).length;
  // Problems with fields inside the menus, named under the bar while the menus are closed.
  const menuProblems = (
    [
      ["workModes", "Remote & hybrid"],
      ["remoteIn", "Remote & hybrid"],
      ["seniority", "Experience"],
      ["postedWithinDays", "Date posted"],
      ["keywordsAny", "More filters"],
      ["keywordsAll", "More filters"],
      ["language", "More filters"],
    ] as const
  )
    .filter(([key]) => errors[key])
    .map(([key, menu]) => `${menu}: ${errors[key]}`);
  const shownSources = sources.filter((source) => !hiddenSources.includes(source.value));
  const allSources = hiddenSources.length === 0;

  return (
    <form
      className={classes.searchBar}
      onSubmit={submit}
      noValidate
      aria-label="Search jobs"
      id={formId}
      data-testid="search-form"
    >
      <div className={classes.searchRow}>
        <div className={classes.searchFields}>
          <TextInput
            ref={roleRef}
            className={classes.searchField}
            classNames={{ input: classes.barInput }}
            aria-label="Role or job title"
            placeholder="Role or keywords"
            aria-describedby={errors.role ? undefined : `${formId}-role-help`}
            name="role"
            autoComplete="off"
            leftSection={<Icon icon={IconSearch} size={22} />}
            leftSectionWidth={52}
            value={values.role}
            onChange={(event) => set("role", event.currentTarget.value)}
            error={errors.role}
          />
          <TextInput
            className={classes.searchField}
            classNames={{ input: classes.barInput }}
            aria-label="Locations"
            placeholder="City or region, e.g. Berlin"
            name="locations"
            autoComplete="off"
            leftSection={<Icon icon={IconMapPin} size={22} />}
            leftSectionWidth={52}
            value={values.locations}
            onChange={(event) => set("locations", event.currentTarget.value)}
            error={errors.locations}
          />
        </div>
        <Button
          type="submit"
          className={classes.searchButton}
          loading={starting}
          disabled={searching}
        >
          Search
        </Button>
      </div>
      <VisuallyHidden id={`${formId}-role-help`}>
        Every word must be in the job title. A level such as Senior is read as the seniority.
        Separate several places with commas.
      </VisuallyHidden>

      <div className={classes.filterChips} role="group" aria-label="Search filters">
        {newCount !== null ? (
          <Button
            variant="default"
            className={classes.newChip}
            data-active={newOnly || undefined}
            aria-pressed={newOnly}
            leftSection={<Icon icon={IconSparkles} size={20} />}
            onClick={() => onNewOnlyChange?.(!newOnly)}
            data-testid="new-chip"
          >
            New{" "}
            <span className={classes.newChipCount} data-numeric>
              {newCount}
            </span>
          </Button>
        ) : null}
        <FilterMenu
          label="Remote & hybrid"
          title="Work mode"
          icon={IconDeviceLaptop}
          position="bottom-start"
          activeCount={values.workModes.length + (values.remoteIn.trim() ? 1 : 0)}
          onClose={onFiltersClosed}
          onClear={() => onChange({ ...values, workModes: [], remoteIn: "" })}
        >
          <Checkbox.Group
            label="Work modes you accept"
            description="None ticked means any."
            value={values.workModes}
            onChange={(modes) => set("workModes", modes as WorkMode[])}
            error={errors.workModes}
          >
            <div className={classes.searchBar}>
              {WORK_MODES.map((mode) => (
                <Checkbox key={mode} value={mode} label={workModeLabel(mode)} />
              ))}
            </div>
          </Checkbox.Group>
          <TextInput
            label="Or remote within"
            description="Also accept remote roles in these countries or regions, e.g. Germany."
            name="remote_in"
            autoComplete="off"
            value={values.remoteIn}
            onChange={(event) => set("remoteIn", event.currentTarget.value)}
            error={errors.remoteIn}
          />
        </FilterMenu>

        <FilterMenu
          label="Experience"
          title="Experience"
          icon={IconBriefcase}
          position="bottom-start"
          activeCount={values.seniority ? 1 : 0}
          onClose={onFiltersClosed}
          onClear={() => set("seniority", "")}
          clearLabel="Any level"
        >
          <Radio.Group
            label="Seniority"
            value={values.seniority}
            onChange={(level) => set("seniority", level as Seniority | "")}
            error={errors.seniority}
          >
            <div className={classes.searchBar}>
              <Radio value="" label="Any level" />
              {SENIORITIES.map((level) => (
                <Radio key={level} value={level} label={seniorityLabel(level) ?? level} />
              ))}
            </div>
          </Radio.Group>
        </FilterMenu>

        <FilterMenu
          label="Date posted"
          title="Date posted"
          icon={IconCalendar}
          position="bottom-start"
          activeCount={values.postedWithinDays ? 1 : 0}
          onClose={onFiltersClosed}
          onClear={() => set("postedWithinDays", "")}
          clearLabel="Any time"
        >
          <Radio.Group
            label="Posted within"
            value={values.postedWithinDays}
            onChange={(days) => set("postedWithinDays", days)}
            error={errors.postedWithinDays}
          >
            <div className={classes.searchBar}>
              <Radio value="" label="Any time" />
              {postedChoices.map((days) => (
                <Radio key={days} value={String(days)} label={postedLabel(days)} />
              ))}
            </div>
          </Radio.Group>
        </FilterMenu>

        <FilterMenu
          label={allSources ? "All sources" : `${shownSources.length} sources`}
          ariaLabel={
            allSources
              ? "All sources"
              : `${shownSources.length} sources: ${shownSources.map((source) => source.label).join(", ") || "none"}`
          }
          title="Show results from"
          icon={IconStack2}
          position="bottom-start"
          activeCount={allSources ? 0 : shownSources.length}
          onClear={() => onHiddenSourcesChange([])}
          clearLabel="Show all sources"
        >
          {sources.length === 0 ? (
            <p className={classes.filterHint}>
              Search first: the sources of the results show here.
            </p>
          ) : (
            sources.map((source) => (
              <Checkbox
                key={source.value}
                checked={!hiddenSources.includes(source.value)}
                onChange={(event) =>
                  onHiddenSourcesChange(
                    event.currentTarget.checked
                      ? hiddenSources.filter((value) => value !== source.value)
                      : [...hiddenSources, source.value],
                  )
                }
                label={
                  <>
                    {source.label} <span className={classes.sourceCount}>({source.count})</span>
                  </>
                }
              />
            ))
          )}
          <p className={classes.filterHint}>
            Narrows the results shown. It does not search again; choose which sources are searched
            under Job sources.
          </p>
        </FilterMenu>

        <FilterMenu
          label="More filters"
          title="More filters"
          icon={IconAdjustmentsHorizontal}
          position="bottom-start"
          width={380}
          activeCount={moreCount + moreErrors}
          onClose={onFiltersClosed}
        >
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
            label="Keywords (all of these)"
            description="Comma-separated. Every one must appear."
            name="keywords_all"
            autoComplete="off"
            value={values.keywordsAll}
            onChange={(event) => set("keywordsAll", event.currentTarget.value)}
            error={errors.keywordsAll}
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
          <p className={classes.filterHint}>
            Not every source states the language, the posting date or the work mode. The search
            details name each source that could not apply a filter.
          </p>
          <div className={classes.filterRow}>
            <Button
              variant="default"
              size="compact-md"
              onClick={onUseExample}
              loading={exampleLoading}
            >
              Use the example
            </Button>
            <Button variant="subtle" size="compact-md" onClick={onClear}>
              Clear the form
            </Button>
          </div>
        </FilterMenu>
      </div>
      {menuProblems.length > 0 ? (
        <p className={classes.filterProblem} role="alert" data-testid="filter-problems">
          Check the filters. {menuProblems.join(" ")}
        </p>
      ) : null}
    </form>
  );
}
