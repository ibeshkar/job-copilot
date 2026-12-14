// What: what the screen shows for a file without a usable text layer (a scan or an image
//       export): what was found, how to provide a text-based version, and the upload
//       action right there.
// Why: no review happened, so nothing here may look like one — no findings list, no edits,
//      no export. The explanation and the steps come from the API.

"use client";

import { Title } from "@mantine/core";
import { IconPhotoOff } from "@tabler/icons-react";

import { Icon } from "@/components";

import classes from "./ats.module.css";
import { CvUpload } from "./CvUpload";
import { plural } from "./model";
import { Notice } from "./Notice";
import type { CvInsufficientText, CvReview } from "./types";

export interface ScannedNoticeProps {
  info: CvInsufficientText;
  onReviewed: (review: CvReview) => void;
}

export function ScannedNotice({ info, onReviewed }: ScannedNoticeProps) {
  const imagePages = info.image_only_pages ?? [];
  return (
    <div className={classes.stack} data-testid="ats-scanned">
      <Notice
        tone="amber"
        icon={<Icon icon={IconPhotoOff} size={20} />}
        title="This file has no readable text, so it was not reviewed"
      >
        {info.message}
      </Notice>

      <section className={classes.section} aria-labelledby="ats-scanned-found">
        <Title order={2} size="h3" id="ats-scanned-found" className={classes.sectionTitle}>
          What was found
        </Title>
        <dl className={classes.facts}>
          <dt>Text in the file</dt>
          <dd>{plural(info.text_chars, "character")}</dd>
          <dt>Pages</dt>
          <dd>{info.pages}</dd>
          {imagePages.length > 0 ? (
            <>
              <dt>Pages that are only a picture</dt>
              <dd>{imagePages.join(", ")}</dd>
            </>
          ) : null}
        </dl>
      </section>

      <section className={classes.section} aria-labelledby="ats-scanned-howto">
        <Title order={2} size="h3" id="ats-scanned-howto" className={classes.sectionTitle}>
          How to provide a text-based version
        </Title>
        <ol className={classes.howTo}>
          {info.how_to_fix.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <CvUpload label="Upload a text-based version" onReviewed={onReviewed} />
      </section>
    </div>
  );
}
