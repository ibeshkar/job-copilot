// What: the "Quick skills check" of the open role: each skill the listing names, with ✓ and
//       the line of the user's own document it was found in (linking to that document in
//       Memory), or ⚠ "Not found in your documents"; then "Run full fit analysis" and
//       "Tailor my CV →".
// Why: a fast first answer to "does this fit me?" without a paid model run. It is a word
//      match, so the panel says so and every ✓ shows its source; a skill without a literal
//      match is never guessed as present. The full, evidence-based analysis is one click away.
// Used by: ListingCard.tsx (the detail pane of Find jobs).

"use client";

import { Button, Skeleton } from "@mantine/core";
import { IconAlertTriangle, IconArrowRight, IconCheck, IconSparkles } from "@tabler/icons-react";
import Link from "next/link";
import { useId } from "react";

import { ErrorAlert, Icon, UntrustedText } from "@/components";

import { useSkillsCheck } from "./api";
import classes from "./results.module.css";

export interface SkillsCheckPanelProps {
  listingId: number;
  /** Run the full fit analysis (saves the role first when needed). */
  onRunFit: () => void;
  runningFit?: boolean;
  /** Open CV Studio → Tailor with this role (saves it first when needed). */
  onTailor: () => void;
  tailoring?: boolean;
  /** Disable both actions, e.g. while another action of the pane runs. */
  busy?: boolean;
}

function documentHref(documentId: number | null): string {
  return documentId === null ? "/memory#documents" : `/memory#document-${documentId}`;
}

export function SkillsCheckPanel({
  listingId,
  onRunFit,
  runningFit = false,
  onTailor,
  tailoring = false,
  busy = false,
}: SkillsCheckPanelProps) {
  const headingId = useId();
  const check = useSkillsCheck(listingId);
  const data = check.data ?? null;

  return (
    <>
      <section
        className={classes.skills}
        aria-labelledby={headingId}
        aria-busy={check.isLoading || undefined}
        data-testid="skills-check"
      >
        <div className={classes.skillsHead}>
          <h3 className={classes.skillsTitle} id={headingId}>
            Quick skills check
          </h3>
          <Button
            variant="subtle"
            className={classes.tailor}
            rightSection={<Icon icon={IconArrowRight} size={20} />}
            onClick={onTailor}
            loading={tailoring}
            disabled={busy}
          >
            Tailor my CV
          </Button>
        </div>

        {check.isLoading ? (
          <div role="status" aria-label="Checking skills" className={classes.skillsLoading}>
            <Skeleton height={18} width="60%" />
            <Skeleton height={18} width="70%" />
            <Skeleton height={18} width="50%" />
          </div>
        ) : null}
        <ErrorAlert
          error={check.error}
          title="Couldn't check the skills"
          onRetry={() => void check.refetch()}
          retrying={check.isFetching}
        />

        {data && !data.has_documents ? (
          <p className={classes.skillsEmpty}>
            You have no documents to check against yet.{" "}
            <Link href="/memory#documents">Add your CV in Memory</Link>.
          </p>
        ) : null}
        {data && data.skills.length === 0 ? (
          <p className={classes.skillsEmpty}>This listing names no skills that can be checked.</p>
        ) : null}
        {data && data.skills.length > 0 ? (
          <ul className={classes.skillList}>
            {data.skills.map((item) =>
              item.status === "found" && item.evidence ? (
                <li key={item.skill} className={classes.skill} data-status="found">
                  <span className={classes.skillFound}>
                    <Icon icon={IconCheck} size={20} label="Found" />
                  </span>
                  <span className={classes.skillText}>
                    <span>
                      <strong>
                        <UntrustedText as="span" text={item.skill} preserveLineBreaks={false} />
                      </strong>{" "}
                      — found in{" "}
                      <Link
                        href={documentHref(item.evidence.document_id)}
                        title={`Passage ${item.evidence.chunk_id}`}
                      >
                        {item.evidence.doc_name}
                      </Link>
                    </span>
                    <UntrustedText
                      as="span"
                      text={`“${item.evidence.snippet}”`}
                      className={classes.skillQuote}
                      preserveLineBreaks={false}
                    />
                  </span>
                </li>
              ) : (
                <li key={item.skill} className={classes.skill} data-status="not_found">
                  <span className={classes.skillMissing}>
                    <Icon icon={IconAlertTriangle} size={20} label="Not found" />
                  </span>
                  <span className={classes.skillText}>
                    <span>
                      <strong>
                        <UntrustedText as="span" text={item.skill} preserveLineBreaks={false} />
                      </strong>{" "}
                      — not found in your documents
                    </span>
                  </span>
                </li>
              ),
            )}
          </ul>
        ) : null}

        <div className={classes.skillsActions}>
          <Button
            variant="default"
            leftSection={<Icon icon={IconSparkles} size={20} />}
            onClick={onRunFit}
            loading={runningFit}
            disabled={busy}
          >
            Run full fit analysis
          </Button>
        </div>
      </section>
      <p className={classes.skillsNote}>
        {data?.note ?? "Word match against your documents. The full fit analysis checks evidence."}
      </p>
    </>
  );
}
