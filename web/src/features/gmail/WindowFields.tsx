// What: the two date inputs that choose the period the sync may look at.
// Why: native date inputs are labelled, work with the keyboard and open the phone's own date
//      picker. The end date is optional: without it new mail is included.

import { TextInput } from "@mantine/core";

import { todayIsoDay } from "./format";
import classes from "./gmail.module.css";
import type { SyncWindow } from "./types";

export interface WindowFieldsProps {
  value: SyncWindow;
  onChange: (value: SyncWindow) => void;
  /** Messages from the server for `window_after` / `window_before`. */
  errors?: { after?: string; before?: string };
  disabled?: boolean;
  legend?: string;
}

export function WindowFields({
  value,
  onChange,
  errors = {},
  disabled = false,
  legend = "Period to search",
}: WindowFieldsProps) {
  const today = todayIsoDay();
  return (
    <fieldset className={classes.fields}>
      <legend>{legend}</legend>
      <TextInput
        type="date"
        label="From"
        description="The first day that is searched."
        value={value.after}
        max={today}
        onChange={(event) => onChange({ ...value, after: event.currentTarget.value })}
        error={errors.after}
        disabled={disabled}
      />
      <TextInput
        type="date"
        label="Until (optional)"
        description="This day is not included. Leave empty to include new mail."
        value={value.before}
        min={value.after || undefined}
        onChange={(event) => onChange({ ...value, before: event.currentTarget.value })}
        error={errors.before}
        disabled={disabled}
      />
    </fieldset>
  );
}
