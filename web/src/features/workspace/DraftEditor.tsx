// What: the editor for one draft revision — the cover letter (subject, salutation, body,
//       closing, recipient lines) and the CV bullets, as plain text fields.
// Why: letters are plain text, so a well-made textarea is the right tool: it works with every
//      keyboard, screen reader and spell checker, and nothing here can turn text into markup.
//      Paragraphs are separated by an empty line; bullets are one per line. The body is kept at
//      a readable line length. Server-side field errors show under the field they are about.
// Used by: DraftPanel.

"use client";

import { Textarea, TextInput } from "@mantine/core";

import classes from "./DraftPanel.module.css";
import { splitBullets, splitParagraphs, type EditorValue } from "./model";

export interface DraftEditorProps {
  value: EditorValue;
  onChange: (value: EditorValue) => void;
  /** Field errors by editor field (from the API's `error.fields`). */
  errors?: Partial<Record<keyof EditorValue, string>>;
  disabled?: boolean;
  readOnly?: boolean;
}

function words(text: string): number {
  return text.split(/\s+/).filter(Boolean).length;
}

export function DraftEditor({
  value,
  onChange,
  errors = {},
  disabled = false,
  readOnly = false,
}: DraftEditorProps) {
  const set =
    (field: keyof EditorValue) =>
    (event: { currentTarget: { value: string } }): void =>
      onChange({ ...value, [field]: event.currentTarget.value });
  const paragraphs = splitParagraphs(value.body).length;
  const bullets = splitBullets(value.bullets).length;
  const common = { disabled, readOnly };

  return (
    <div className={classes.editor}>
      <fieldset className={classes.fieldset} data-part="cover-letter">
        <legend className={classes.legend}>Cover letter</legend>
        <div className={classes.letter}>
          <TextInput
            label="Subject"
            value={value.subject}
            onChange={set("subject")}
            error={errors.subject}
            {...common}
          />
          <TextInput
            label="Salutation"
            value={value.salutation}
            onChange={set("salutation")}
            error={errors.salutation}
            {...common}
          />
          <Textarea
            label="Letter text"
            description={`Separate paragraphs with an empty line. ${paragraphs} ${
              paragraphs === 1 ? "paragraph" : "paragraphs"
            }, ${words(value.body)} words.`}
            value={value.body}
            onChange={set("body")}
            error={errors.body}
            autosize
            minRows={10}
            maxRows={32}
            spellCheck
            classNames={{ input: classes.letterInput }}
            {...common}
          />
          <TextInput
            label="Closing"
            value={value.closing}
            onChange={set("closing")}
            error={errors.closing}
            {...common}
          />
          <details className={classes.recipient}>
            <summary>Recipient lines</summary>
            <div className={classes.recipientFields}>
              <TextInput
                label="Company"
                value={value.recipient_company}
                onChange={set("recipient_company")}
                error={errors.recipient_company}
                {...common}
              />
              <TextInput
                label="Department (optional)"
                value={value.recipient_department}
                onChange={set("recipient_department")}
                error={errors.recipient_department}
                {...common}
              />
              <TextInput
                label="City and country (optional)"
                value={value.recipient_city_country}
                onChange={set("recipient_city_country")}
                error={errors.recipient_city_country}
                {...common}
              />
            </div>
          </details>
        </div>
      </fieldset>

      <fieldset className={classes.fieldset} data-part="cv-bullets">
        <legend className={classes.legend}>CV bullets</legend>
        <div className={classes.letter}>
          <Textarea
            label="Bullets tailored to this job"
            description={`One bullet per line. ${bullets} ${bullets === 1 ? "bullet" : "bullets"}.`}
            value={value.bullets}
            onChange={set("bullets")}
            error={errors.bullets}
            autosize
            minRows={4}
            maxRows={20}
            spellCheck
            {...common}
          />
        </div>
      </fieldset>
    </div>
  );
}
