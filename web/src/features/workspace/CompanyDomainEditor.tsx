// What: the employer's web domain that the company logo uses, where it came from, and "Edit"
//       to correct it (a domain, none at all, or back to the domain the app found itself).
// Why: the app finds the domain from the posting link, a Greenhouse link or the employer's
//      emails, and leaves it empty when unsure (initials). When it picks the wrong one, this
//      is how the user fixes the logo; their choice is kept and never replaced by the app.
// Used by: WorkspaceView.tsx (the job details header).

"use client";

import { Button, Popover, TextInput } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorAlert } from "@/components";
import { api, type ApiError, type Schemas } from "@/lib/api";

import { call, invalidateJob } from "./api";
import type { JobDetail } from "./types";
import classes from "./workspace.module.css";

const SOURCE_LABELS: Record<string, string> = {
  user: "you entered it",
  posting: "from the posting link",
  greenhouse: "from the Greenhouse job link",
  gmail: "from the employer's emails",
  "name-lookup": "from the company name",
};

/** "wellenreiter.de, from the posting link" / "None (initials)". */
export function domainSummary(
  domain: string | null | undefined,
  source: string | null | undefined,
) {
  if (!domain)
    return source === "user" ? "None, by your choice (initials)" : "None found (initials)";
  const from = source ? SOURCE_LABELS[source] : undefined;
  return from ? `${domain}, ${from}` : domain;
}

export function CompanyDomainEditor({ jobId, job }: { jobId: number; job: JobDetail }) {
  const queryClient = useQueryClient();
  const [opened, setOpened] = useState(false);
  const [value, setValue] = useState(job.company_domain ?? "");

  const save = useMutation<Schemas["JobUpdated"], ApiError, string | null>({
    mutationFn: (company_domain) =>
      call(() =>
        api.PATCH("/api/v1/jobs/{job_id}", {
          params: { path: { job_id: jobId } },
          body: { company_domain },
        }),
      ),
    onSuccess: async () => {
      await invalidateJob(queryClient, jobId);
      await queryClient.invalidateQueries({ queryKey: ["jobs", "board"] });
      setOpened(false);
    },
  });

  const open = () => {
    setValue(job.company_domain ?? "");
    save.reset();
    setOpened(true);
  };

  return (
    <span className={classes.metaItem} data-testid="company-domain">
      <span className={classes.domainText}>
        <span className={classes.domainLabel}>Logo domain:</span>{" "}
        {domainSummary(job.company_domain, job.company_domain_source)}
      </span>
      <Popover
        opened={opened}
        onChange={setOpened}
        position="bottom-start"
        trapFocus
        returnFocus
        withinPortal
        width={340}
      >
        <Popover.Target>
          <Button
            variant="subtle"
            size="compact-sm"
            onClick={() => (opened ? setOpened(false) : open())}
            aria-label="Edit the logo domain"
            aria-expanded={opened}
          >
            Edit
          </Button>
        </Popover.Target>
        <Popover.Dropdown>
          <form
            className={classes.domainForm}
            aria-label="Logo domain"
            onSubmit={(event) => {
              event.preventDefault();
              save.mutate(value.trim());
            }}
          >
            <TextInput
              label="Employer's web domain"
              description="Like acme.com. Leave it empty to show initials instead of a logo."
              value={value}
              onChange={(event) => setValue(event.currentTarget.value)}
              error={save.error?.fields.company_domain}
              autoComplete="off"
              spellCheck={false}
              data-autofocus
            />
            <div className={classes.domainActions}>
              <Button type="submit" size="compact-md" loading={save.isPending}>
                Save
              </Button>
              <Button variant="default" size="compact-md" onClick={() => setOpened(false)}>
                Cancel
              </Button>
              {job.company_domain_source === "user" ? (
                <Button
                  variant="subtle"
                  size="compact-md"
                  onClick={() => save.mutate(null)}
                  disabled={save.isPending}
                >
                  Find it automatically
                </Button>
              ) : null}
            </div>
            <ErrorAlert error={save.error} title="Couldn't save the domain" hideFields />
          </form>
        </Popover.Dropdown>
      </Popover>
    </span>
  );
}
